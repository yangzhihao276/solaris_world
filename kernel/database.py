"""世界引擎的 SQLite 存储。公开方法接受实体或字典，返回独立的 JSON 字典。"""

import asyncio
from collections import deque
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
import zlib

from . import models
from .contracts import EventNames, PLAYER_ID, RELATION_STAGES


TZ = timezone(timedelta(hours=8))
# 只有此处列出的列名/表名参与 SQL 拼接。查询列始终由校验后的同一份 JSON 生成。
ENTITIES = {
    'world_state': (models.WorldState, ('id',)),
    'player_profile': (models.PlayerProfile, ('id',)),
    'regions': (models.RegionPack, ('id',)),
    'locations': (models.LocationNode, ('id', 'region_id')),
    'characters': (models.CharacterProfile, ('id', 'current_location_id', 'active_tier')),
    'relations': (models.RelationEdge, ('source_id', 'target_id')),
    'events': (models.WorldEvent, ('id', 'world_time_iso', 'tick_id', 'region_id', 'is_milestone', 'is_public')),
    'daily_summaries': (None, ('world_date',)),
    'story_arcs': (models.StoryArc, ('id', 'status')),
    'secret_diaries': (models.SecretDiary, ('id', 'character_id', 'world_date')),
    'todos': (models.PlayerTodo, ('id', 'character_id', 'status', 'due_time_iso')),
    'compiler_drafts': (None, ('id', 'status')),
}
STORY_TABLES = ('regions', 'locations', 'characters', 'relations', 'events', 'daily_summaries', 'story_arcs', 'secret_diaries', 'todos')
WORLD_FIELDS = ('world_time_iso', 'clock_mode', 'speed_multiplier', 'tick_count', 'prologue_completed', 'global_weather', 'player_location_id')
DYNAMIC_FIELDS = {'mood', 'mood_score', 'energy', 'resonance_stability', 'current_activity', 'inner_monologue', 'world_knowledge', 'short_term_goal', 'aftermath_hook', 'current_outfit'}
SNAP_META = 'id,label,is_auto,created_at_iso,world_time_iso,tick_count'
EVENT_ORDER = 'world_time_iso DESC,tick_id DESC,id DESC'
DELIVERED = "status='sent' AND is_dry_run=0"


class DatabaseError(ValueError):
    def __init__(self, status_code, code):
        super().__init__(code)
        self.status_code = status_code
        self.code = code


def _wall(value=None):
    if value is None:
        return datetime.now(TZ)
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(TZ) if value.tzinfo else value.replace(tzinfo=TZ)


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _dict(value):
    return value.model_dump(mode='json') if isinstance(value, models.BaseModel) else dict(value)


@contextmanager
def _transaction(conn, *, write=True):
    # 整个读改写过程在同一工作线程。包括 COMMIT 失败在内，异常必须回滚。
    conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _statements(text):
    start = 0
    for i, char in enumerate(text):
        if char == ';' and sqlite3.complete_statement(text[start:i+1]):
            yield text[start:i+1]
            start = i+1
    # sqlite3 接受尾部注释和省略末尾分号的单条 SQL，语法错误仍由它报告。
    if text[start:].strip():
        yield text[start:]


async def _finish(awaitable):
    """保留任务引用；重复取消也等到线程及其提交后处理结束，再传播取消。"""
    task = asyncio.ensure_future(awaitable)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


def _rows(conn, sql, args=()):
    return [json.loads(row[0]) for row in conn.execute(sql, args)]


def _one(conn, table, key):
    columns = ENTITIES[table][1][:2 if table == 'relations' else 1]
    where = ' AND '.join(f'{column}=?' for column in columns)
    row = conn.execute(f'SELECT data_json FROM {table} WHERE {where}', key).fetchone()
    if row is None:
        return None
    data = json.loads(row[0])
    if table == 'regions':
        data['locations'] = _rows(conn, 'SELECT data_json FROM locations WHERE region_id=? ORDER BY id', key)
    return data


def _list(conn, table):
    cols = ENTITIES[table][1]
    rows = _rows(conn, f"SELECT data_json FROM {table} ORDER BY {','.join(cols)}")
    if table == 'regions':
        nodes = {}
        for node in _list(conn, 'locations'):
            nodes.setdefault(node['region_id'], []).append(node)
        for region in rows:
            region['locations'] = nodes.get(region['id'], [])
    return rows


def _bindings(conn, data):
    items = [models.ChannelBinding.model_validate(b) for b in data.get('channel_bindings', [])]
    keys = [(b.channel_type, b.bound_session_umo) for b in items if b.bound_session_umo]
    if len(keys) != len(set(keys)):
        raise DatabaseError(409, 'SESSION_BINDING_CONFLICT')
    active = {(b.channel_type, b.bound_session_umo) for b in items if b.enabled and b.bound_session_umo}
    if active:
        for other in _rows(conn, 'SELECT data_json FROM characters WHERE id<>?', (data['id'],)):
            if any((b['channel_type'], b['bound_session_umo']) in active for b in other['channel_bindings'] if b['enabled']):
                raise DatabaseError(409, 'SESSION_BINDING_CONFLICT')
    if sum(b.enabled and b.is_primary for b in items) > 1:
        raise DatabaseError(400, 'INVALID_CHANNEL_BINDING')
    resolved = []
    for binding in items:
        if binding.api_key == '***已配置***':
            old = _one(conn, 'characters', (data['id'],)) or {}
            fields = ('channel_type','bound_session_umo') if binding.bound_session_umo else ('channel_type','bot_uid','target_id')
            matches = [b for b in old.get('channel_bindings', []) if all(b[k] == getattr(binding,k) for k in fields)]
            if len(matches) != 1 or not matches[0]['api_key']:
                raise DatabaseError(400, 'INVALID_CHANNEL_BINDING')
            binding = binding.model_copy(update={'api_key':matches[0]['api_key']})
        # 复制模型再转成 JSON，确保校验和密钥替换不修改调用方传入的数组。
        resolved.append(binding.model_dump(mode='json'))
    data['channel_bindings'] = resolved


def _put(conn, table, value, *, ignore=False):
    model, cols = ENTITIES[table]
    data = _dict(value)
    if table == 'characters':
        _bindings(conn, data)
    if model:
        data = model.model_validate(data).model_dump(mode='json')
    values = [1 if table == 'world_state' else data[c] for c in cols]
    names = (*cols, 'data_json')
    keys = cols[:2 if table == 'relations' else 1]
    action = 'NOTHING' if ignore else 'UPDATE SET ' + ','.join(f'{c}=excluded.{c}' for c in names if c not in keys)
    conn.execute(f"INSERT INTO {table}({','.join(names)}) VALUES({','.join('?' for _ in names)}) ON CONFLICT({','.join(keys)}) DO {action}", (*values, _dump(data)))
    if table == 'events':
        conn.execute('DELETE FROM event_participants WHERE event_id=?', (data['id'],))
        conn.executemany('INSERT INTO event_participants VALUES(?,?)', ((data['id'], p) for p in dict.fromkeys(data['participants'])))
    return data


def _require_unoccupied(conn, location_id):
    player = _one(conn, 'player_profile', (PLAYER_ID,)) or {}
    world = _one(conn, 'world_state', (1,))
    if (location_id in (player.get('home_location_id'), world['player_location_id']) or
            conn.execute('SELECT 1 FROM characters WHERE current_location_id=?', (location_id,)).fetchone()):
        raise DatabaseError(409, 'LOCATION_IN_USE')


def compiler_has_forbidden_fields(value):
    if isinstance(value, dict):
        return bool({'active_tier', 'channel_bindings'} & value.keys()) or any(
            compiler_has_forbidden_fields(item) for item in value.values())
    return isinstance(value, list) and any(map(compiler_has_forbidden_fields, value))


def _compiler_fields(old, suggestion, patch):
    result = dict(suggestion)
    for key in (*old.get('locked_fields', ()), 'locked_fields'):
        expected = old.get(key, [] if key == 'locked_fields' else None)
        if key in patch and patch[key] != expected:
            raise DatabaseError(409, 'LOCKED_FIELD_CONFLICT')
        result.pop(key, None)
        if key in old:
            result[key] = old[key]
    return result


def _replace_region_locations(conn, region_id, old_nodes, nodes, patched):
    graph = {n['id']: n for n in _list(conn, 'locations')}
    previous = {n['id']: n for n in old_nodes}
    replacements = {}
    for node in nodes:
        key = node['id']
        if (not key.strip() or key in replacements or node['region_id'] != region_id or
                key in graph and key not in previous):
            raise DatabaseError(400, 'INVALID_DRAFT_PAYLOAD')
        replacements[key] = _compiler_fields(previous.get(key, {}), node, node if patched else {})

    removed = previous.keys() - replacements.keys()
    known = (graph.keys() - removed) | replacements.keys()
    for key in removed:
        _require_unoccupied(conn, key)
    for node in graph.values():
        if node['region_id'] != region_id and removed.intersection(node['neighbors']):
            raise DatabaseError(409, 'LOCATION_IN_USE')
    for key, node in replacements.items():
        neighbors = node.get('neighbors', [])
        if removed.intersection(neighbors):
            raise DatabaseError(409, 'LOCATION_IN_USE')
        if key in neighbors or len(set(neighbors)) != len(neighbors) or set(neighbors) - known:
            raise DatabaseError(400, 'INVALID_DRAFT_PAYLOAD')
    conn.executemany('DELETE FROM locations WHERE region_id=? AND id=?', ((region_id, key) for key in removed))
    return [_put(conn, 'locations', node) for node in replacements.values()]


class _ScheduleLock(asyncio.Lock):
    """记录持有者，使调度器可将互斥区从模型调用延长到数据库提交。"""
    owner = None

    async def acquire(self):
        await super().acquire()
        self.owner = asyncio.current_task()
        return True

    def release(self):
        self.owner = None
        super().release()


class WorldDatabase:
    def __init__(self, data_dir=None, event_bus=None, *, migrations_dir=None, schedule_lock=None):
        if data_dir is None:
            data_dir = Path(os.environ['ASTRBOT_DATA_DIR']) / 'plugin_data' / 'astrbot_plugin_solaris_world'
        self.path = Path(data_dir) / 'world.db'
        self.migrations_dir = Path(migrations_dir) if migrations_dir else Path(__file__).with_name('migrations')
        self.event_bus = event_bus
        # 推演/闲置调用方可持有此锁覆盖模型调用至结算；连接锁只覆盖实际 SQL。
        self.schedule_lock = schedule_lock if schedule_lock is not None else _ScheduleLock()
        self._lock = asyncio.Lock()
        self._conn = None
        self._closed = False

    async def initialize(self):
        def open_db():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
            try:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA journal_mode=WAL')
                conn.execute('PRAGMA synchronous=NORMAL')
                conn.execute('PRAGMA foreign_keys=ON')
                files = sorted((int(p.name.split('_', 1)[0]), p) for p in self.migrations_dir.glob('*.sql'))
                if not files or len({v for v, _ in files}) != len(files):
                    raise ValueError('迁移缺失或版本重复')
                for version, path in files:
                    with _transaction(conn):
                        conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version INT PRIMARY KEY NOT NULL,applied_at TEXT NOT NULL)')
                        if conn.execute('SELECT 1 FROM schema_migrations WHERE version=?', (version,)).fetchone():
                            continue
                        for statement in _statements(path.read_text(encoding='utf-8-sig')):
                            conn.execute(statement)
                        conn.execute('INSERT INTO schema_migrations VALUES(?,?)', (version, _wall().isoformat()))
                with _transaction(conn):
                    _put(conn, 'world_state', models.WorldState(world_time_iso=_wall().isoformat()), ignore=True)
            except BaseException:
                conn.close()
                raise
            self._conn = conn
        async with self._lock:
            if self._closed:
                raise RuntimeError('数据库已关闭')
            if self._conn is None:
                await _finish(asyncio.to_thread(open_db))

    async def close(self):
        self._closed = True
        async def release():
            async with self._lock:
                if self._conn is not None:
                    await asyncio.to_thread(self._conn.close)
                    self._conn = None
        await _finish(release())

    async def _run(self, fn, *, write=False, notify=False, after_commit=None, deadline=None):
        notices = []
        def work():
            if write:
                with _transaction(self._conn):
                    return fn(self._conn, notices) if notify else fn(self._conn)
            return fn(self._conn)
        async with self._lock:
            if self._closed or self._conn is None:
                raise RuntimeError('数据库未打开')
            # 取消时仍收齐提交结果；锁外发通知，订阅者可安全回查此连接。
            task = asyncio.create_task(asyncio.to_thread(work))
            try:
                result = await _finish(task)
                cancelled = False
            except asyncio.CancelledError:
                result = task.result()
                cancelled = True
        if (self.event_bus and notices) or after_commit:
            async def publish():
                if self.event_bus:
                    for name, payload in notices:
                        await self.event_bus.publish(name, payload)
                if after_commit:
                    await after_commit()
            if deadline is None:
                await _finish(publish())
            else:
                # 在途 SQL 已收尾，外部订阅不享受事务的取消保护。
                await asyncio.wait_for(publish(), max(0, deadline - asyncio.get_running_loop().time()))
        if cancelled:
            raise asyncio.CancelledError
        return result

    async def get_entity(self, table, *key):
        return await self._run(lambda c: _one(c, table, key))

    async def list_entities(self, table):
        return await self._run(lambda c: _list(c, table))

    async def save_entity(self, table, value):
        if table in ('events', 'relations'):
            raise ValueError('事件和关系须使用专用结算入口')
        return await self._run(lambda c: _put(c, table, value), write=True)

    async def get_world_state(self):
        return await self.get_entity('world_state', 1)

    async def update_world_state(self, **fields):
        return await self._run(lambda c: _put(c, 'world_state', _one(c, 'world_state', (1,)) | fields), write=True)

    async def save_character(self, character):
        return await self.save_entity('characters', character)

    async def update_character_state(self, character_id, changes):
        return await self._run(lambda c: _update_character(c, character_id, changes), write=True)

    async def save_channel_bindings(self, character_id, bindings):
        def save(c):
            data = _one(c, 'characters', (character_id,))
            if data is None:
                raise KeyError(character_id)
            return _put(c, 'characters', data | {'channel_bindings': bindings})
        return await self._run(save, write=True)

    async def import_world_pack(self, *, regions=(), locations=(), characters=(), player_profile=None, story_arcs=(), relations=()):
        def load(c):
            def merge(table, item):
                item = _dict(item)
                old = _one(c, table, (item['id'],)) or {}
                for field in (*old.get('locked_fields', ()), 'locked_fields'):
                    if field in old:
                        item[field] = old[field]
                return _put(c, table, item)
            for region in regions:
                stored = merge('regions', region)
                for node in stored['locations']:
                    merge('locations', node)
            for table, items in [('locations', locations), ('characters', characters), ('story_arcs', story_arcs)]:
                for item in items:
                    merge(table, item)
            if player_profile is not None:
                _put(c, 'player_profile', player_profile)
            for edge in relations:
                _put(c, 'relations', edge, ignore=True)
        await self._run(load, write=True)

    async def read_world_pack(self):
        """在同一 SQLite 读快照中投影可导出的世界包实体。"""
        def project(conn):
            with _transaction(conn, write=False):
                tables = ('regions', 'locations', 'characters', 'story_arcs', 'relations')
                data = {table: _list(conn, table) for table in tables}
                for character in data['characters']:
                    character['channel_bindings'] = []
                data['player_profile'] = _one(conn, 'player_profile', (PLAYER_ID,))
                return data
        return await self._run(project)

    async def save_settings(self, world_settings=None, player_profile=None):
        """控制台校验门禁后调用；按字段合并并一次提交世界与档案。"""
        def save(c):
            world = _one(c, 'world_state', (1,))
            player = _one(c, 'player_profile', (PLAYER_ID,))
            if world_settings:
                world = _put(c, 'world_state', world | world_settings)
            if player_profile:
                merged = (player or {}) | player_profile
                if not _one(c, 'locations', (merged.get('home_location_id'),)):
                    raise DatabaseError(404, 'LOCATION_NOT_FOUND')
                player = _put(c, 'player_profile', merged)
            return {'world_state':world, 'player_profile':player}
        return await self._run(save, write=True)

    async def commit_compiler_draft(self, draft_id, patched_payload=None):
        """草案与正式实体同事务读改写，锁定字段检查以提交时的正式版本为准。"""
        def commit(c):
            draft = _one(c, 'compiler_drafts', (draft_id,))
            if draft is None:
                raise DatabaseError(404, 'DRAFT_NOT_FOUND')
            if draft['status'] != 'pending':
                raise DatabaseError(409, 'DRAFT_NOT_PENDING')
            table = {'region':'regions', 'character':'characters', 'story_arc':'story_arcs'}[draft['draft_type']]
            target = draft['target_id']
            old = _one(c, table, (target,)) or {}
            patch = {} if patched_payload is None else patched_payload
            if not isinstance(patch, dict) or not isinstance(draft['payload'], dict):
                raise DatabaseError(400, 'INVALID_DRAFT_PAYLOAD')
            candidate = draft['payload'] | patch
            if candidate.get('id') != target or draft['payload'].get('id') != target:
                raise DatabaseError(400, 'INVALID_DRAFT_PAYLOAD')
            if compiler_has_forbidden_fields(draft['payload']) or compiler_has_forbidden_fields(patch):
                raise DatabaseError(400, 'COMPILER_FIELD_FORBIDDEN')
            merged = old | _compiler_fields(old, candidate, patch)
            if table == 'regions' and 'locations' in candidate and 'locations' not in old.get('locked_fields', ()):
                # 先做完整模型校验，但以原始补丁判断显式字段，避免默认值被误判为人工改锁。
                models.RegionPack.model_validate(merged)
                merged['locations'] = _replace_region_locations(c, target, old.get('locations', []),
                                                               candidate['locations'], 'locations' in patch)
            entity = _put(c, table, merged)
            if table == 'characters' and not _one(c, 'locations', (entity['current_location_id'],)):
                raise DatabaseError(400, 'INVALID_DRAFT_PAYLOAD')
            _put(c, 'compiler_drafts', draft | {'status':'committed','updated_at_iso':_wall().isoformat()})
            return dict(draft_id=draft_id, committed_type=draft['draft_type'], target_id=target)
        return await self._run(commit, write=True)

    async def discard_compiler_draft(self, draft_id):
        def discard(c):
            draft = _one(c, 'compiler_drafts', (draft_id,))
            if draft is None:
                raise DatabaseError(404, 'DRAFT_NOT_FOUND')
            if draft['status'] == 'pending':
                _put(c, 'compiler_drafts', draft | {'status':'discarded', 'updated_at_iso':_wall().isoformat()})
            elif draft['status'] != 'discarded':
                raise DatabaseError(409, 'DRAFT_NOT_PENDING')
            return {'discarded_id':draft_id}
        return await self._run(discard, write=True)

    async def move_player(self, location_id):
        def move(c):
            if not _one(c, 'locations', (location_id,)):
                raise DatabaseError(404, 'LOCATION_NOT_FOUND')
            world = _one(c, 'world_state', (1,))
            if world['player_location_id'] != location_id:
                world = _put(c, 'world_state', world | {'player_location_id':location_id})
            present = _rows(c, "SELECT data_json FROM characters WHERE current_location_id=? AND active_tier<>'dormant' ORDER BY id", (location_id,))
            return {'world_state':world, 'present_characters':present}
        return await self._run(move, write=True)

    async def delete_location(self, location_id):
        def remove(c):
            node = _one(c, 'locations', (location_id,))
            if not node:
                raise DatabaseError(404, 'LOCATION_NOT_FOUND')
            _require_unoccupied(c, location_id)
            removed = len(node['neighbors'])
            c.execute('DELETE FROM locations WHERE id=?', (location_id,))
            for other in _rows(c, 'SELECT data_json FROM locations'):
                if location_id in other['neighbors']:
                    removed += other['neighbors'].count(location_id)
                    other['neighbors'] = [n for n in other['neighbors'] if n != location_id]
                    _put(c, 'locations', other)
            return {'deleted_id':location_id, 'removed_relations_count':removed}
        return await self._run(remove, write=True)

    async def save_locations(self, locations):
        """一次校验整批候选图，允许引用同批后续新增的地点。"""
        def save(c):
            items = [_dict(node) for node in locations]
            ids = [node.get('id') for node in items]
            if not ids or None in ids or len(set(ids)) != len(ids):
                raise DatabaseError(400, 'INVALID_LOCATION')
            known = set(ids) | {row[0] for row in c.execute('SELECT id FROM locations')}
            result = []
            for patch in items:
                old = _one(c, 'locations', (patch['id'],)) or {}
                merged = old | patch
                if not c.execute('SELECT 1 FROM regions WHERE id=?', (merged.get('region_id'),)).fetchone():
                    raise DatabaseError(404, 'REGION_NOT_FOUND')
                neighbors = merged.get('neighbors', [])
                if patch['id'] in neighbors or len(set(neighbors)) != len(neighbors):
                    raise DatabaseError(400, 'INVALID_LOCATION')
                if set(neighbors) - known:
                    raise DatabaseError(404, 'LOCATION_NOT_FOUND')
                changed = {k for k in patch if k not in ('id','locked_fields') and old.get(k) != patch[k]}
                merged['locked_fields'] = sorted(set(old.get('locked_fields', [])) | changed)
                result.append(_put(c, 'locations', merged))
            return result
        return await self._run(save, write=True)

    async def apply_relation_delta(self, source_id, target_id, affection_delta, trust_delta, source_module, *, trace_id=''):
        return await self._run(lambda c, n: _relation(c, n, source_id, target_id, source_module, trace_id, delta=(affection_delta, trust_delta)), write=True, notify=True)

    async def save_relation_manual(self, source_id, target_id, *, source_module='mod_world_packs', trace_id='', **fields):
        return await self._run(lambda c, n: _relation(c, n, source_id, target_id, source_module, trace_id, fields=fields), write=True, notify=True)

    async def _scheduled_commit(self, commit, schedule_locked, **notify_options):
        # 普通调用自行取锁。调度器若在持锁期间用 wait_for 创建子任务，显式传入
        # schedule_locked=True，由父任务负责等待子任务结束并释放同一把锁。
        if schedule_locked or getattr(self.schedule_lock, 'owner', None) is asyncio.current_task():
            if not self.schedule_lock.locked():
                raise RuntimeError('调度锁未持有')
            return await self._run(commit, write=True, notify=True, **notify_options)
        async with self.schedule_lock:
            return await self._run(commit, write=True, notify=True, **notify_options)

    async def commit_event_with_moves(
        self, event, moves=(), character_updates=None, relation_deltas=(), *, trace_id='',
        world_updates=None, schedule_locked=False, clock_advance=None, queued_drop_id=None,
        arc_update=None, local_weather=None, day_close=None, after_commit=None, deadline=None,
    ):
        def commit(c, notices):
            data = _put(c, 'events', event)
            _apply_moves(c, notices, data, moves, trace_id)
            for char_id, changes in (character_updates or {}).items():
                _update_character(c, char_id, changes)
            seen = set()
            for edge in relation_deltas:
                key = (edge['source_id'], edge['target_id'])
                if key in seen:
                    raise ValueError('同一事件重复结算关系')
                seen.add(key)
                _relation(c, notices, *key, 'mod_director', trace_id, delta=(edge['affection_delta'], edge['trust_delta']))
            fields = dict(world_updates or {})
            if fields.keys() - {'world_time_iso', 'tick_count', 'global_weather'}:
                raise ValueError('无效的推演世界字段')
            if data['category'] == 'prologue':
                fields['prologue_completed'] = True
            world = _one(c, 'world_state', (1,))
            if clock_advance:
                runtime = world['ext'].setdefault('clock', {}).setdefault('runtime', {})
                runtime['wall_at_iso'] = clock_advance.wall_at_iso
                if world['low_power_enabled']:
                    runtime.setdefault('enabled_at_iso', clock_advance.wall_at_iso)
                else:
                    runtime.pop('enabled_at_iso', None)
                fields['ext'] = world['ext']
            if fields:
                _put(c, 'world_state', world | fields)
            if queued_drop_id:
                queue = _kv_get(c, 'mod_director', 'god_drops') or []
                if not queue or queue[0]['id'] != queued_drop_id:
                    raise ValueError('空投队列已改变')
                _kv_set(c, 'mod_director', 'god_drops', queue[1:])
            for loc, patch in (local_weather or {}).items():
                if patch:
                    node = _one(c, 'locations', (loc,))
                    if node:
                        node.update({k: v for k,v in patch.items() if k in ('current_weather','tacet_anomaly') and k not in node['locked_fields']})
                        _put(c, 'locations', node)
            if arc_update:
                arc = _one(c, 'story_arcs', (arc_update['id'],))
                if arc and arc['status'] == 'active':
                    arc.update({k: arc_update[k] for k in ('progress', 'current_beat') if k not in arc['locked_fields']})
                    _put(c, 'story_arcs', arc)
            if day_close:
                _put(c, 'daily_summaries', day_close['summary'])
                for diary in day_close['diaries']:
                    _put(c, 'secret_diaries', diary)
                _snapshot(c, day_close['label'], True)
            return data
        if self.schedule_lock.locked() and not schedule_locked and getattr(self.schedule_lock, 'owner', None) is not asyncio.current_task():
            raise DatabaseError(409, 'TICK_IN_PROGRESS')
        return await self._scheduled_commit(commit, schedule_locked, after_commit=after_commit, deadline=deadline)

    async def commit_idle_summary(self, character_id, session_umo, watermark, *, todos=(), character_changes=None, relation_delta=None, trace_id='', expected_watermark=None, schedule_locked=False):
        """调用方持有 schedule_lock 覆盖聊天读取、提取和本次提交；水位线同时作乐观复核。"""
        key = f'idle_watermark:{character_id}:{session_umo}'
        def commit(c, notices):
            if (not isinstance(watermark, dict) or type(watermark.get('last_message_count')) is not int
                    or watermark['last_message_count'] < 0 or not isinstance(watermark.get('last_message_hash'), str)
                    or not isinstance(watermark.get('last_summarized_at_iso'), str)):
                raise ValueError('无效的闲置消费边界')
            _wall(watermark['last_summarized_at_iso'])
            previous = _kv_get(c, 'mod_chat_bridge', key)
            if previous == watermark or previous != expected_watermark:
                return False
            if character_changes:
                _update_character(c, character_id, character_changes)
            for todo in todos:
                data = _dict(todo)
                if data['character_id'] != character_id:
                    raise ValueError('待办角色不匹配')
                _put(c, 'todos', data)
            if relation_delta:
                _relation(c, notices, character_id, PLAYER_ID, 'mod_chat_bridge', trace_id, delta=(relation_delta['affection_delta'], relation_delta['trust_delta']))
            _kv_set(c, 'mod_chat_bridge', key, watermark)
            return True
        return await self._scheduled_commit(commit, schedule_locked)

    async def get_module_kv(self, namespace, key):
        return await self._run(lambda c: _kv_get(c, namespace, key))

    async def set_module_kv(self, namespace, key, value):
        await self._run(lambda c: _kv_set(c, namespace, key, value), write=True)

    async def get_llm_usage_today(self, now=None):
        day = _wall(now).date().isoformat()
        return await self._run(lambda c: _usage(c, day))

    async def record_llm_usage(self, purpose, prompt_tokens=None, completion_tokens=None, total_tokens=None, *, now=None, dry_run=False):
        day = _wall(now).date().isoformat()
        def record(c):
            usage = _usage(c, day)
            if not dry_run:
                increments = dict(call_count=1, prompt_tokens=max(0, int(prompt_tokens or 0)),
                                  completion_tokens=max(0, int(completion_tokens or 0)),
                                  total_tokens=max(0, int(total_tokens or 0)))
                for totals in (usage, usage['by_purpose'].setdefault(purpose, _counts())):
                    for k, n in increments.items():
                        totals[k] += n
                _kv_set(c, 'llm_router', f'llm_usage_today:{day}', {k:v for k,v in usage.items() if k != 'date'})
            return usage
        return await self._run(record, write=not dry_run)

    async def record_proactive_log(self, character_id, *, kind='text', status='sent', event_id='', reason='', summary='', sent_at_iso=None, trace_id='', is_dry_run=False):
        if is_dry_run or status == 'dry_run':
            return None
        when = _wall(sent_at_iso)
        return await self._run(lambda c: c.execute('INSERT INTO proactive_logs(character_id,kind,status,event_id,reason,summary,sent_at_iso,wall_date,trace_id) VALUES(?,?,?,?,?,?,?,?,?)', (character_id,kind,status,event_id,reason,summary,when.isoformat(),when.date().isoformat(),trace_id)).lastrowid, write=True)

    async def already_delivered(self, character_id, event_id, kind):
        return await self._run(lambda c: c.execute(
            f'SELECT 1 FROM proactive_logs WHERE {DELIVERED} AND character_id=? AND event_id=? AND kind=? LIMIT 1',
            (character_id, event_id, kind)).fetchone() is not None)

    async def count_proactive_today(self, kind='text', now=None):
        return await self._run(lambda c: c.execute(f'SELECT count(*) FROM proactive_logs WHERE {DELIVERED} AND kind=? AND wall_date=?', (kind,_wall(now).date().isoformat())).fetchone()[0])

    async def last_proactive_sent_at(self, character_id):
        return await self._run(lambda c: c.execute(f"SELECT max(sent_at_iso) FROM proactive_logs WHERE {DELIVERED} AND character_id=? AND kind='text'", (character_id,)).fetchone()[0])

    async def count_unanswered_proactive(self, character_id):
        return await self._run(lambda c: c.execute(f"SELECT count(*) FROM proactive_logs WHERE {DELIVERED} AND character_id=? AND kind='text' AND answered=0", (character_id,)).fetchone()[0])

    async def mark_proactive_answered(self, character_id):
        return await self._run(lambda c: c.execute(f'UPDATE proactive_logs SET answered=1 WHERE {DELIVERED} AND character_id=? AND answered=0', (character_id,)).rowcount, write=True)

    async def query_proactive_logs(self, *, character_id=None, wall_date=None, kind=None, status=None):
        where, args = _log_filter(character_id, wall_date, kind, status)
        return await self._run(lambda c: [dict(r) for r in c.execute(f'SELECT * FROM proactive_logs WHERE {where} ORDER BY sent_at_iso DESC,id DESC', args)])

    async def clear_proactive_logs(self, *, character_id, wall_date, kind, status):
        """限定角色、日期、类型和状态清理诊断行，已送达账本仍用于冷却和配额。"""
        if not all((character_id, wall_date, kind, status)) or status == 'sent':
            raise ValueError('须指定待清理的诊断日志范围')
        where, args = _log_filter(character_id, wall_date, kind, status)
        return await self._run(lambda c: c.execute(f'DELETE FROM proactive_logs WHERE {where}', args).rowcount, write=True)

    async def query_day_memories(self, start, end, character_id=None):
        # 只取摘要列，不解码事件的调试、内部状态或日记。日期区间左闭右开。
        scope = 'is_public=1' if character_id is None else 'id IN (SELECT event_id FROM event_participants WHERE character_id=?)'
        args = (start, end) if character_id is None else (start, end, character_id)
        sql = f'''SELECT json_extract(data_json,'$.summary') FROM events
            WHERE world_time_iso>=? AND world_time_iso<? AND {scope} ORDER BY {EVENT_ORDER} LIMIT 12'''
        return await self._run(lambda c: [r[0] for r in reversed(c.execute(sql,args).fetchall())])

    async def enqueue_god_drop(self, drop):
        def append(c):
            queue = _kv_get(c, 'mod_director', 'god_drops') or []
            _kv_set(c, 'mod_director', 'god_drops', [*queue, drop])
        await self._run(append, write=True)

    async def director_page(self, diaries, page, page_size, *, character_id=None, region_id=None, category=None, milestone_only=False):
        source = 'secret_diaries' if diaries else 'events'
        order = "world_date DESC,json_extract(data_json,'$.created_at') DESC,id DESC" if diaries else EVENT_ORDER
        clauses, args = [], []
        if character_id is not None:
            clauses.append('character_id=?' if diaries else 'id IN (SELECT event_id FROM event_participants WHERE character_id=?)')
            args.append(character_id)
        for column, value in [('region_id', region_id), ("json_extract(data_json,'$.category')", category)]:
            if value is not None:
                clauses.append(column + '=?')
                args.append(value)
        if milestone_only:
            clauses.append('is_milestone=1')
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        def read(c):
            total = c.execute(f'SELECT COUNT(*) FROM {source}{where}', args).fetchone()[0]
            offset = (page-1)*page_size
            items = [] if offset >= total else _rows(c, f'SELECT data_json FROM {source}{where} ORDER BY {order} LIMIT ? OFFSET ?', (*args,page_size,offset))
            return dict(items=items, total=total, page=page, page_size=page_size)
        return await self._run(read)

    async def director_milestones(self, location_id, limit=15):
        return await self._run(lambda c: _rows(c, f'''SELECT data_json FROM events WHERE is_milestone=1
            ORDER BY (json_extract(data_json,'$.location_id')=?) DESC,{EVENT_ORDER} LIMIT ?''', (location_id, limit)))

    async def query_recent_events(self, limit=8):
        return await self._run(lambda c: _rows(c, f'SELECT data_json FROM events ORDER BY {EVENT_ORDER} LIMIT ?', (max(0,limit),)))

    async def query_character_visible_events(self, character_id, limit=6):
        # 分别限制亲历与当地公开事件，避免公开事件挤掉角色的六条亲历记忆。
        sql = f'''WITH personal AS (SELECT e.* FROM event_participants p JOIN events e ON e.id=p.event_id WHERE p.character_id=? ORDER BY {EVENT_ORDER} LIMIT ?),
            regional AS (SELECT e.* FROM events e WHERE is_public=1 AND region_id=(SELECT l.region_id FROM characters c JOIN locations l ON l.id=c.current_location_id WHERE c.id=?) ORDER BY {EVENT_ORDER} LIMIT ?)
            SELECT data_json FROM (SELECT * FROM personal UNION SELECT * FROM regional) ORDER BY {EVENT_ORDER}'''
        return await self._run(lambda c: _rows(c, sql, (character_id,max(0,limit),character_id,max(0,limit))))

    async def query_character_milestones(self, character_id, limit=15):
        return await self._run(lambda c: _rows(c, f'SELECT data_json FROM events WHERE is_milestone=1 AND (is_public=1 OR id IN (SELECT event_id FROM event_participants WHERE character_id=?)) ORDER BY {EVENT_ORDER} LIMIT ?', (character_id,max(0,limit))))

    async def query_character_diaries(self, character_id, limit=3):
        return await self._run(lambda c: _rows(c, 'SELECT data_json FROM secret_diaries WHERE character_id=? ORDER BY world_date DESC,id DESC LIMIT ?', (character_id,max(0,limit))))

    async def query_daily_summaries(self, world_date=None):
        def read(c):
            end = date.fromisoformat(world_date or _one(c, 'world_state', (1,))['world_time_iso'][:10])
            return _rows(c, 'SELECT data_json FROM daily_summaries WHERE world_date BETWEEN ? AND ? ORDER BY world_date DESC', ((end-timedelta(days=6)).isoformat(),end.isoformat()))
        return await self._run(read)

    async def query_due_todos(self, world_time_iso):
        return await self._run(lambda c: _rows(c, "SELECT data_json FROM todos WHERE status='pending' AND julianday(due_time_iso)<=julianday(?,'+1 day') ORDER BY julianday(due_time_iso),id", (world_time_iso,)))

    async def list_snapshots(self):
        return await self._run(lambda c: [_meta(r) for r in c.execute(f'SELECT {SNAP_META} FROM snapshots ORDER BY created_at_iso DESC,id DESC')])

    async def create_snapshot(self, label='', is_auto=False):
        return await self._run(lambda c: _snapshot(c, label, is_auto), write=True)

    async def delete_snapshot(self, snapshot_id):
        def delete(c):
            row = _snapshot_row(c, snapshot_id, 'is_auto')
            if row['is_auto']:
                raise DatabaseError(400, 'AUTO_SNAPSHOT_PROTECTED')
            c.execute('DELETE FROM snapshots WHERE id=?', (snapshot_id,))
            return {'deleted_id':snapshot_id}
        return await self._run(delete, write=True)

    async def rollback_snapshot(self, snapshot_id):
        # 先取得调度权，再读快照，避免解压和恢复之间插入推演。缺失目标不建备份。
        if self.schedule_lock.locked():
            raise DatabaseError(409, 'TICK_IN_PROGRESS')
        async with self.schedule_lock:
            def restore(c):
                payload = _decode(_snapshot_row(c, snapshot_id, 'payload_format_version,payload_codec,payload_blob'))
                with _transaction(c):
                    _snapshot_row(c, snapshot_id, 'id')
                    backup = _snapshot(c, '读档前保护备份', False)
                with _transaction(c):
                    warnings = _restore(c, payload)
                result = {'restored_id':snapshot_id, 'backup_id':backup['id']}
                if warnings:
                    result['warnings'] = warnings
                return result
            return await self._run(restore)


def _relation(c, notices, source, target, module, trace, *, delta=None, fields=None):
    if not source or not target or source == PLAYER_ID or source == target:
        raise ValueError('无效的有向关系端点')
    for endpoint in (source, target):
        if endpoint != PLAYER_ID and not c.execute('SELECT 1 FROM characters WHERE id=?', (endpoint,)).fetchone():
            raise DatabaseError(404, 'CHARACTER_NOT_FOUND')
    stored = _one(c, 'relations', (source, target))
    old = stored or dict(source_id=source, target_id=target, stage='stranger', affection=0, trust=0,
                         tags=[], latest_impression='', updated_at='', ext={})
    new = dict(old)
    if delta is None:
        if fields.keys() - {'stage', 'affection', 'trust', 'tags', 'latest_impression', 'ext'}:
            raise ValueError('无效的手动关系字段')
        new.update(fields)
    else:
        cap = {'mod_director':12, 'mod_chat_bridge':8}.get(module, 100)
        for key, change in zip(('affection', 'trust'), delta):
            if type(change) is not int:
                raise ValueError('关系增量须为整数')
            new[key] = max(0, min(100, old[key] + max(-cap, min(cap, change))))
        thresholds = ((25,25), (50,50), (72,70), (90,88))
        desired = sum(new['affection'] >= a and new['trust'] >= t for a,t in thresholds)
        current = RELATION_STAGES.index(old['stage'])
        new['stage'] = RELATION_STAGES[current + max(-1, min(1, desired-current))]
    new = models.RelationEdge.model_validate(new).model_dump(mode='json')
    if new == old and (stored is not None or delta is not None):
        return old
    new['updated_at'] = _wall().isoformat()
    _put(c, 'relations', new)
    notices.append((EventNames.RELATION_CHANGED, dict(source_id=source, target_id=target,
        old_stage=old['stage'], new_stage=new['stage'], affection=new['affection'], trust=new['trust'],
        affection_delta=new['affection']-old['affection'], trust_delta=new['trust']-old['trust'],
        source_module=module, trace_id=trace)))
    return new


def _update_character(c, char_id, changes):
    if changes.keys() - DYNAMIC_FIELDS or char_id == PLAYER_ID:
        raise ValueError('无效的角色动态字段')
    char = _one(c, 'characters', (char_id,))
    if char is None:
        raise KeyError(char_id)
    for key, value in changes.items():
        if key == 'current_outfit':
            char['visual'][key] = value
        else:
            char[key] = value
    return _put(c, 'characters', char)


def is_reachable(nodes, start, end, beacon=None):
    # 只沿已声明的有向邻接边走；跨区边必须接触指定信标，不能借远处信标瞬移。
    if start not in nodes or end not in nodes:
        return False
    if beacon is not None and nodes.get(beacon, {}).get('node_type') != 'beacon':
        return False
    queue = deque([start])
    seen = {start}
    while queue:
        here = queue.popleft()
        if here == end:
            return True
        for nxt in nodes[here]['neighbors']:
            if nxt in seen or nxt not in nodes:
                continue
            if nodes[here]['region_id'] != nodes[nxt]['region_id'] and beacon not in (here, nxt):
                continue
            seen.add(nxt)
            queue.append(nxt)
    return False


def _apply_moves(c, notices, event, moves, trace_id):
    if event['scene_mode'] == 'remote':
        if moves:
            raise ValueError('远程剧场不能移动角色')
        return
    nodes = {n['id']:n for n in _rows(c, 'SELECT data_json FROM locations')}
    scene = event['location_id']
    if scene not in nodes or nodes[scene]['region_id'] != event['region_id']:
        raise ValueError('场景地点与大区不匹配')
    moved = set()
    for move in moves:
        cid, start, end = (move[k] for k in ('character_id', 'from_location_id', 'to_location_id'))
        plan = next((p for p in event['planned_moves'] if all(p.get(k) == move.get(k) for k in ('character_id','from_location_id','to_location_id'))), None)
        if cid == PLAYER_ID or cid in moved or plan is None:
            raise ValueError('无效或未计划的移动')
        beacon = plan.get('via_beacon_id')
        if move.get('via_beacon_id', beacon) != beacon:
            raise ValueError('移动信标与计划不匹配')
        char = _one(c, 'characters', (cid,))
        if not char or char['current_location_id'] != start or not is_reachable(nodes, start, end, beacon):
            raise ValueError('移动起点已变化或目标不可达')
        moved.add(cid)
        if start != end:
            _put(c, 'characters', char | {'current_location_id':end})
            notices.append((EventNames.CHARACTER_MOVED, dict(character_id=cid, from_location_id=start,
                to_location_id=end, event_id=event['id'], source_module='mod_director', trace_id=trace_id)))
    for cid in event['participants']:
        if cid == PLAYER_ID:
            location = _one(c, 'world_state', (1,))['player_location_id']
        else:
            char = _one(c, 'characters', (cid,))
            location = char and char['current_location_id']
        if not is_reachable(nodes, location, scene):
            raise ValueError('现场参与者不能抵达场景')


def _kv_get(c, namespace, key):
    row = c.execute('SELECT value_json FROM module_kv WHERE namespace=? AND key=?', (namespace,key)).fetchone()
    return json.loads(row[0]) if row else None


def _kv_set(c, namespace, key, value):
    c.execute('INSERT INTO module_kv VALUES(?,?,?,?) ON CONFLICT(namespace,key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at', (namespace,key,_dump(value),_wall().isoformat()))


def _log_filter(character_id, wall_date, kind, status):
    fields = {'character_id':character_id, 'wall_date':wall_date, 'kind':kind, 'status':status}
    filters = {k:v for k,v in fields.items() if v is not None}
    return ' AND '.join(f'{key}=?' for key in filters) or '1', tuple(filters.values())


def _counts():
    return dict(call_count=0, prompt_tokens=0, completion_tokens=0, total_tokens=0)


def _usage(c, day):
    counts = _kv_get(c, 'llm_router', f'llm_usage_today:{day}') or (_counts() | {'by_purpose':{}})
    return counts | {'date':day}


def _snapshot_row(c, snapshot_id, columns):
    row = c.execute(f'SELECT {columns} FROM snapshots WHERE id=?', (snapshot_id,)).fetchone()
    if row is None:
        raise DatabaseError(404, 'SNAPSHOT_NOT_FOUND')
    return row


def _meta(row):
    return dict(row) | {'is_auto':bool(row['is_auto'])}


def _snapshot(c, label, auto):
    world = _one(c, 'world_state', (1,))
    payload = {'world_state':{k:world[k] for k in WORLD_FIELDS}}
    payload['world_state']['ext'] = {k:{'story':v['story']} for k,v in world['ext'].items() if isinstance(v,dict) and 'story' in v}
    for table in STORY_TABLES:
        payload[table] = _rows(c, f'SELECT data_json FROM {table}')
    # 绑定是最新运行配置，快照中也不保存旧密钥。参与索引由事件参与者确定性重建。
    for char in payload['characters']:
        char.pop('channel_bindings', None)
    for event in payload['events']:
        event.pop('trace', None)
    summary = dict(id=uuid4().hex, label=label, is_auto=bool(auto), created_at_iso=_wall().isoformat(),
                   world_time_iso=world['world_time_iso'], tick_count=world['tick_count'])
    c.execute(f'INSERT INTO snapshots({SNAP_META},payload_codec,payload_format_version,payload_blob) VALUES(?,?,?,?,?,?,?,?,?)',
              (*summary.values(), 'zlib', 1, zlib.compress(_dump(payload).encode('utf-8'))))
    if auto:
        c.execute('DELETE FROM snapshots WHERE id IN (SELECT id FROM snapshots WHERE is_auto=1 ORDER BY created_at_iso DESC,id DESC LIMIT -1 OFFSET 14)')
    return summary


def _decode(row):
    if row['payload_format_version'] != 1 or row['payload_codec'] != 'zlib':
        raise ValueError('不支持的快照格式')
    data = json.loads(zlib.decompress(row['payload_blob']).decode('utf-8'))
    if not isinstance(data, dict) or data.keys() != {'world_state', *STORY_TABLES}:
        raise ValueError('快照表清单不完整')
    world = data['world_state']
    if not isinstance(world, dict) or world.keys() != {*WORLD_FIELDS,'ext'}:
        raise ValueError('无效的世界状态快照')
    models.WorldState.model_validate(world)
    if any(not isinstance(value, dict) or value.keys() != {'story'} for value in world['ext'].values()):
        raise ValueError('无效的剧情扩展快照')
    for table in STORY_TABLES:
        if not isinstance(data[table], list):
            raise ValueError('快照表格式错误')
        model, cols = ENTITIES[table]
        keys = set()
        for entry in data[table]:
            if model:
                model.model_validate(entry)
            key = tuple(entry[k] for k in cols[:2 if table == 'relations' else 1])
            if key in keys:
                raise ValueError('快照包含重复记录')
            keys.add(key)
    return data


def _restore(c, data):
    world = _one(c, 'world_state', (1,))
    story = data['world_state']
    world.update({k:story[k] for k in WORLD_FIELDS})
    # 只替换 story 子树；当前 runtime、未分类旧键和以后新增的设置继续保留。
    ext = world['ext']
    for namespace, value in list(ext.items()):
        if isinstance(value, dict) and 'story' in value:
            del value['story']
            if not value and namespace not in story['ext']:
                del ext[namespace]
    for namespace, value in story['ext'].items():
        if isinstance(ext.setdefault(namespace, {}), dict):
            ext[namespace]['story'] = value['story']
    _put(c, 'world_state', world)
    current_chars = {r['id']:r for r in _rows(c, 'SELECT data_json FROM characters')}
    current_regions = {r['id']:r for r in _rows(c, 'SELECT data_json FROM regions')}
    for table in reversed(STORY_TABLES):
        c.execute(f'DELETE FROM {table}')
    for table in STORY_TABLES:
        for record in data[table]:
            if table == 'characters' and record['id'] in current_chars:
                current = current_chars[record['id']]
                record['channel_bindings'] = current['channel_bindings']
                if current['visual']['avatar_url'].startswith('asset://'):
                    record['visual']['avatar_url'] = current['visual']['avatar_url']
            if table == 'regions' and record['id'] in current_regions:
                url = current_regions[record['id']]['background_image_url']
                if url.startswith('asset://'):
                    record['background_image_url'] = url
            if table == 'events':
                record['trace'] = {}
            _put(c, table, record)
    player = _one(c, 'player_profile', (PLAYER_ID,))
    if player and not _one(c, 'locations', (player['home_location_id'],)):
        anchor = c.execute("""SELECT id FROM locations WHERE json_extract(data_json,'$.node_type') IN ('safehouse','hub')
            ORDER BY CASE json_extract(data_json,'$.node_type') WHEN 'safehouse' THEN 0 ELSE 1 END,id LIMIT 1""").fetchone()
        if not anchor:
            raise ValueError('读档后的玩家家园无有效安全锚点')
        _put(c, 'player_profile', player | {'home_location_id':anchor[0]})
        return [f'玩家家园已回退至 {anchor[0]}']
    return []
