"""世界内容包的离线加载入口与控制台编辑接口。"""

import asyncio
import base64
import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import ValidationError

if '.' in __package__:
    from ..kernel import models
    from ..kernel.assets import AssetError, AssetManager
    from ..kernel.clock import WorldClock
    from ..kernel.console_service import redact
    from ..kernel.contracts import CONTRACT_VERSION, PLAYER_ID, RouteSpec
    from ..kernel.database import DatabaseError, _list, _one, _put
    from .base import WorldModule
else:
    from kernel import models
    from kernel.assets import AssetError, AssetManager
    from kernel.clock import WorldClock
    from kernel.console_service import redact
    from kernel.contracts import CONTRACT_VERSION, PLAYER_ID, RouteSpec
    from kernel.database import DatabaseError, _list, _one, _put
    from modules.base import WorldModule


MESSAGES = {
    'INVALID_REQUEST': '请求字段不正确', 'INVALID_REGION': '大区字段不正确',
    'INVALID_LOCATION': '地点字段不正确', 'INVALID_CHARACTER': '角色字段不正确',
    'INVALID_CHANNEL_BINDING': '通道绑定格式、主绑定或密钥标识不正确',
    'INVALID_RELATION': '关系方向或字段不正确', 'ASSET_NOT_FOUND': '底图素材不存在',
    'REGION_NOT_FOUND': '所属大区不存在', 'LOCATION_NOT_FOUND': '引用的地点不存在',
    'LOCATION_IN_USE': '玩家或角色仍在使用这个地点', 'CHARACTER_NOT_FOUND': '关系端点角色不存在',
    'SESSION_BINDING_CONFLICT': '会话绑定重复或已被其他角色启用',
}


class PackError(ValueError):
    def __init__(self, code, detail='', status=400):
        self.code = code
        self.status = status
        super().__init__(MESSAGES[code] + ('，' + detail if detail else ''))


def fields(data, allowed, required, code):
    if not isinstance(data, dict):
        raise PackError(code, '需要 JSON 对象')
    invalid = (data.keys() - allowed) | (set(required) - data.keys())
    if invalid:
        raise PackError(code, '请检查字段 ' + ', '.join(sorted(invalid)))
    for key in required:
        if key.endswith('id') and not (isinstance(data[key], str) and data[key].strip()):
            raise PackError(code, key + ' 不能为空')


def validated(model, data, code):
    try:
        return model.model_validate(data, strict=True).model_dump(mode='json')
    except ValidationError as exc:
        path = '.'.join(map(str, exc.errors(include_input=False)[0]['loc']))
        raise PackError(code, '请检查字段 ' + path) from None


def locked_patch(old, patch):
    changed = {k for k, v in patch.items() if k != 'id' and old.get(k) != v}
    return old | patch | {'locked_fields': sorted(set(old.get('locked_fields', [])) | changed)}


def read_file(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'), parse_constant=invalid_number)
    except (ValueError, OSError) as exc:
        raise ValueError(f'{path.name}：无法读取有效 JSON') from exc


def invalid_number(token):
    raise ValueError('JSON 数字必须有限')


def read_directory(root):
    data = {'schema_version': CONTRACT_VERSION, 'player_profile': read_file(root / 'player.json')}
    for folder, key in [('regions', 'regions'), ('characters', 'characters'), ('arcs', 'story_arcs')]:
        rows = []
        for path in sorted((root / folder).glob('*.json')):
            item = read_file(path)
            rows.append(pack_row(PACK_MODELS[key], item, f'{folder}/{path.name}'))
        if not rows:
            raise ValueError(f'{folder}：缺少实体文件')
        data[key] = rows
    edges = read_file(root / 'relations.json')
    if not isinstance(edges, dict) or edges.keys() != {'schema_version', 'items'} or edges['schema_version'] != CONTRACT_VERSION:
        raise ValueError('relations.json：版本或结构不正确')
    data['relations'] = edges['items']
    return data


PACK_MODELS = {'regions': models.RegionPack, 'locations': models.LocationNode,
               'characters': models.CharacterProfile, 'story_arcs': models.StoryArc, 'relations': models.RelationEdge}


def pack_row(model, item, path):
    try:
        return model.model_validate(item, strict=True).model_dump(mode='json')
    except ValidationError as exc:
        raise ValueError(f'{path}：字段 {exc.errors(include_input=False)[0]["loc"]} 无效') from None


def index_rows(model, items, path):
    if not isinstance(items, list):
        raise ValueError(f'{path}：需要实体数组')
    rows = {}
    for i, item in enumerate(items):
        row = pack_row(model, item, f'{path}[{i}]')
        key = (row['source_id'], row['target_id']) if model is models.RelationEdge else row['id']
        if not key or key in rows:
            raise ValueError(f'{path}[{i}]：标识为空或重复 {key}')
        rows[key] = row
    return rows


def unpack(data):
    if not isinstance(data, dict) or data.get('schema_version') != CONTRACT_VERSION:
        raise ValueError('世界包版本不正确')
    rows = {key: index_rows(model, data.get(key), key) for key, model in PACK_MODELS.items() if key != 'locations'}
    player = pack_row(models.PlayerProfile, data.get('player_profile'), 'player.json')
    nodes = {}
    for rid, region in rows['regions'].items():
        for node in region.pop('locations'):
            if not node['id'] or node['id'] in nodes or node['region_id'] != rid:
                raise ValueError(f'大区 {rid}：地点 {node["id"]} 重复或归属无效')
            nodes[node['id']] = node
    if 'locations' in data:
        flat = index_rows(models.LocationNode, data['locations'], 'locations')
        if nodes != flat:
            raise ValueError('locations：扁平与嵌套地点不一致')
    rows['locations'] = nodes
    if player['id'] != PLAYER_ID or player['home_location_id'] not in nodes:
        raise ValueError('player.json：玩家标识或 home_location_id 无效')
    chars = rows['characters']
    if PLAYER_ID in chars:
        raise ValueError('characters：玩家标识不可用作角色标识')
    for source, target in rows['relations']:
        if source not in chars or source == target or (target != PLAYER_ID and target not in chars):
            raise ValueError(f'relations.json：无效的关系端点 {source} → {target}')
    validate_graph(rows)
    return rows, player


def validate_graph(rows, existing=None):
    existing = existing or {}
    known_nodes = rows['locations'].keys() | existing.get('locations', {}).keys()
    known_regions = rows['regions'].keys() | existing.get('regions', {}).keys()
    known_characters = rows['characters'].keys() | existing.get('characters', {}).keys()
    nodes = rows['locations']
    for key, node in nodes.items():
        adjacent = node['neighbors']
        if (node['region_id'] not in known_regions or key in adjacent or len(set(adjacent)) != len(adjacent)
                or set(adjacent) - known_nodes):
            raise ValueError(f'地点 {key}：region_id 或 neighbors 无效')
    for key, arc in rows['story_arcs'].items():
        if set(arc['involved_characters']) - known_characters:
            raise ValueError(f'暗线 {key}：involved_characters 无效')


class WorldPacksModule(WorldModule):
    id = 'mod_world_packs'
    name = '世界内容包'
    description = '加载、编辑与导出世界内容包'
    route_namespace = 'world_packs'

    def __init__(self, db, packs_dir=None, *, registry=None, assets=None, logger=None, clock=None):
        super().__init__()
        self.db = db
        self.packs_dir = Path(packs_dir) if packs_dir is not None else Path(__file__).resolve().parents[1] / 'world_packs'
        self.registry = registry
        self.assets = assets if assets is not None else AssetManager(db.path.parent)
        self.logger = logger
        self.clock = clock if clock is not None else WorldClock()

    def ui_panels(self):
        return [models.UIPanelSpec(id='characters', title='角色档案', icon='user', order=30,
                                   module_js='./js/panels/characters.js', badge_key='pending_todos')]

    async def setup(self):
        if self.registry is not None:
            self.registry.register_module(self)
            self.cleanup.callback(self.registry.modules.unregister, self.id)
        try:
            # 玩家档案与整批首发数据在同一个事务提交，旧安装也可直接识别。
            if await self.db.get_entity('player_profile', PLAYER_ID) is None:
                await asyncio.to_thread(self._install_assets)
                await self.load_packs()


        except BaseException:
            await self.teardown()
            raise

    def _install_assets(self):
        for image in (self.packs_dir / 'assets').glob('*.webp'):
            with image.open('rb') as stream:
                raw = stream.read(5 * 1024 * 1024 + 1)
            result = self.assets.upload_asset(image.name, 'image/webp', base64.b64encode(raw).decode('ascii'))
            if result['asset_name'] != image.name:
                raise ValueError('首发素材内容与世界包引用不一致')

    async def teardown(self):
        await super().teardown()

    async def load_packs(self, source=None):
        """读取目录，或重导 export 的聚合对象。校验、锁合并、地点回退和关系写入共同提交。"""
        data = source if isinstance(source, dict) else await asyncio.to_thread(read_directory, Path(source or self.packs_dir))
        rows, player = unpack(data)

        def load(conn):
            warnings = []
            # 旧锁和运行中的位置必须在数据库写锁内读取，避免覆盖同时发生的人工编辑或移动。
            tables = ('regions', 'locations', 'characters', 'story_arcs')
            existing = {t: {v['id']: v for v in _list(conn, t)} for t in tables}
            valid_locations = rows['locations'].keys() | existing['locations'].keys()
            for table in tables:
                for key, item in rows[table].items():
                    old = existing[table].get(key, {})
                    for field in (*old.get('locked_fields', []), 'locked_fields'):
                        if field in old and field != 'locations':
                            item[field] = old[field]
            validate_graph(rows, existing)
            nodes = rows['locations']
            anchor = next((k for k, v in nodes.items() if v['node_type'] in ('safehouse', 'hub')), None)

            def locate(owner, location):
                if location in nodes:
                    return location
                if anchor is None:
                    raise ValueError(f'{owner}：地点 {location} 不存在，且没有安全屋或枢纽可供回退')
                warnings.append(f'{owner} 的地点 {location} 不在包中，已回退到 {anchor}')
                return anchor

            world = _one(conn, 'world_state', (1,))
            current = locate('玩家', world['player_location_id'])
            if current != world['player_location_id']:
                _put(conn, 'world_state', world | {'player_location_id': current})
            for char in rows['characters'].values():
                previous = existing['characters'].get(char['id'], {}).get('current_location_id')
                if previous in valid_locations:
                    char['current_location_id'] = previous
                else:
                    char['current_location_id'] = locate(char['id'], char['current_location_id'])
            _put(conn, 'player_profile', player)
            for table, items in rows.items():
                for key, item in items.items():
                    try:
                        _put(conn, table, item, ignore=table == 'relations')
                    except DatabaseError as exc:
                        raise ValueError(f'{table}/{key}：{MESSAGES.get(exc.code, "实体校验失败")}') from None
            return warnings

        warnings = await self.db._run(load, write=True)
        for msg in warnings:
            if self.logger is None:
                logging.getLogger(__name__).warning('%s', msg)
            else:
                self.logger.log('WARNING', self.id, 'location.fallback', msg)

    def web_routes(self):
        def spec(path, action, code):
            async def handle(params, body):
                try:
                    data = await action(params if path == 'export' else body)
                    return 200, redact(data)
                except PackError as exc:
                    return exc.status, dict(code=exc.code, message=redact(str(exc)))
                except DatabaseError as exc:
                    return exc.status_code, dict(code=exc.code, message=MESSAGES[exc.code])
                except ValidationError:
                    return 400, dict(code=code, message=MESSAGES[code])
            return RouteSpec(method='GET' if path == 'export' else 'POST', path=path, handler=handle)
        return [spec('region/save', self.save_region, 'INVALID_REGION'),
                spec('location/save', self.save_locations, 'INVALID_LOCATION'),
                spec('location/delete', self.delete_location, 'INVALID_REQUEST'),
                spec('character/save', self.save_character, 'INVALID_CHARACTER'),
                spec('relation/save', self.save_relation, 'INVALID_RELATION'),
                spec('export', self.export, 'INVALID_REQUEST')]

    async def save_region(self, data):
        code = 'INVALID_REGION'
        fields(data, models.RegionPack.model_fields.keys() - {'locked_fields', 'locations'}, {'id'}, code)
        url = data.get('background_image_url', '')
        if not isinstance(url, str):
            raise PackError(code, 'background_image_url')
        if url.startswith('asset://'):
            try:
                await asyncio.to_thread(self.assets.get_asset, url[8:])
            except AssetError as exc:
                if exc.status_code == 500:
                    raise
                if exc.status_code == 404:
                    raise PackError('ASSET_NOT_FOUND', status=404) from None
                raise PackError(code, 'background_image_url') from None
        elif url:
            try:
                parsed = urlsplit(url)
                if parsed.scheme not in ('http', 'https') or not parsed.hostname:
                    raise ValueError
            except ValueError:
                raise PackError(code, 'background_image_url') from None

        def save(conn):
            old = _one(conn, 'regions', (data['id'],)) or {}
            row = validated(models.RegionPack, locked_patch(old, data), code)
            return {'region': _put(conn, 'regions', row)}
        return await self.db._run(save, write=True)

    async def save_locations(self, data):
        code = 'INVALID_LOCATION'
        items = [data]
        if isinstance(data, dict) and 'locations' in data:
            items = data['locations']
            if len(data) != 1 or not isinstance(items, list) or not items:
                raise PackError(code, 'locations 需要非空数组且不能混用单条字段')

        def save(conn):
            # 先构造最终候选，再逐条检查邻接；同批中新节点的输入次序不影响校验。
            candidates = {}
            for i, patch in enumerate(items):
                key = patch.get('id') if isinstance(patch, dict) else None
                try:
                    fields(patch, models.LocationNode.model_fields.keys() - {'locked_fields'}, {'id', 'x', 'y'}, code)
                    if key in candidates:
                        raise PackError(code, 'id 重复')
                    old = _one(conn, 'locations', (key,)) or {}
                    row = validated(models.LocationNode, locked_patch(old, patch), code)
                    if not _one(conn, 'regions', (row['region_id'],)):
                        raise PackError('REGION_NOT_FOUND', 'region_id', 404)
                    candidates[key] = row
                except PackError as exc:
                    raise PackError(exc.code, f'locations[{i}] ({key})：{exc}', exc.status) from None
            for i, (key, row) in enumerate(candidates.items()):
                neighbors = row['neighbors']
                detail = f'locations[{i}] ({key})：neighbors'
                if key in neighbors or len(neighbors) != len(set(neighbors)):
                    raise PackError(code, detail)
                if any(n not in candidates and not _one(conn, 'locations', (n,)) for n in neighbors):
                    raise PackError('LOCATION_NOT_FOUND', detail, 404)
            return {'locations': [_put(conn, 'locations', row) for row in candidates.values()]}
        return await self.db._run(save, write=True)

    async def delete_location(self, data):
        fields(data, {'location_id'}, {'location_id'}, 'INVALID_REQUEST')
        return await self.db.delete_location(data['location_id'])

    async def save_character(self, data):
        code = 'INVALID_CHARACTER'
        fields(data, models.CharacterProfile.model_fields.keys() - {'locked_fields'}, {'id'}, code)
        if data['id'] == PLAYER_ID:
            raise PackError(code, 'id')
        if 'visual' in data:
            fields(data['visual'], models.VisualProfile.model_fields.keys(), (), code)
        if 'channel_bindings' in data:
            bindings = data['channel_bindings']
            if not isinstance(bindings, list):
                raise PackError('INVALID_CHANNEL_BINDING')
            for binding in bindings:
                fields(binding, models.ChannelBinding.model_fields.keys(), (), 'INVALID_CHANNEL_BINDING')
                validated(models.ChannelBinding, binding, 'INVALID_CHANNEL_BINDING')

        def save(conn):
            old = _one(conn, 'characters', (data['id'],)) or {}
            patch = dict(data)
            if 'visual' in patch:
                patch['visual'] = old.get('visual', {}) | patch['visual']
            row = locked_patch(old, patch)
            # 绑定交给 _put 在同一事务内检查重复、查找旧密钥。先校验档案其余部分，避免
            # CharacterProfile 的通用校验器先于内核吞掉应返回 409 的绑定冲突。
            char = validated(models.CharacterProfile, row | {'channel_bindings': []}, code)
            if not _one(conn, 'locations', (char['current_location_id'],)):
                raise PackError('LOCATION_NOT_FOUND', 'current_location_id', 404)
            bindings = []
            for item in row.get('channel_bindings', []):
                binding = models.ChannelBinding.model_validate(item).model_dump(mode='json')
                if binding['api_key'] == '***已配置***' and not binding['bound_session_umo']:
                    identity = ('channel_type', 'bot_uid', 'target_id')
                    matches = [b for b in old.get('channel_bindings', []) if not b['bound_session_umo']
                               and all(b[k] == binding[k] for k in identity)]
                    if len(matches) != 1 or not matches[0]['api_key']:
                        raise PackError('INVALID_CHANNEL_BINDING')
                    binding['api_key'] = matches[0]['api_key']
                bindings.append(binding)
            char['channel_bindings'] = bindings
            return {'character': _put(conn, 'characters', char)}
        return await self.db._run(save, write=True)

    async def save_relation(self, data):
        code = 'INVALID_RELATION'
        endpoints = {'source_id', 'target_id'}
        fields(data, endpoints | {'affinity', 'trust', 'stage', 'tags', 'impression'}, endpoints, code)
        source, target = data['source_id'], data['target_id']
        if source == PLAYER_ID or source == target or not data.keys() - endpoints:
            raise PackError(code)
        aliases = {'affinity': 'affection', 'impression': 'latest_impression'}
        patch = {aliases.get(k, k): v for k, v in data.items() if k not in endpoints}
        validated(models.RelationEdge, dict(source_id=source, target_id=target, stage='stranger', affection=0,
                  trust=0, latest_impression='', updated_at='') | patch, code)
        return {'relation': await self.db.save_relation_manual(source, target, **patch)}

    async def export(self, params):
        fields(params or {}, set(), (), 'INVALID_REQUEST')

        data = await self.db.read_world_pack()
        return redact(dict(schema_version=CONTRACT_VERSION, exported_at_iso=self.clock.now().isoformat(), **data))
