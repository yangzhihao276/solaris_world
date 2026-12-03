"""Solaris 结构化日志。宿主注入插件数据目录及 AstrBot 日志对象。"""

from collections import deque
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from threading import RLock
from typing import NamedTuple
from uuid import uuid4

from .models import LogRecord, WorldState


_WALL_TIME = timezone(timedelta(hours=8))
_MAX_BYTES = 5 * 1024 * 1024
_LEVELS = ('DEBUG', 'INFO', 'WARNING', 'ERROR')
_MASK = '***REDACTED***'
_SECRET = r'(?:[\w-]*?(?:api[_-]?key|token|secret|password)|authorization)'
_PRIVATE = r'(?:(?:raw_|model_|system_|user_)?prompt|(?:raw_)?(?:config|request)(?:_body)?)'
_PRIVATE_KEY = re.compile(_PRIVATE, re.I)
_SECRET_KEY = re.compile(_SECRET, re.I)
# 先处理带引号的完整值（包括空格），再处理头部、查询串和散落的密钥。
# 不按文本长度或中文字符密度判断秘密，独立前缀只消费凭据字符。
_ASSIGN = re.compile(rf'''(["']?(?:api[_-]?key|x-api-key|token|secret|password|authorization)["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:Bearer\s+)?[^\s,;&}}\]"'，。]+)''', re.I)
_BEARER = re.compile(r'(Bearer\s+)[A-Za-z0-9._~+/=-]+', re.I)
_PREFIX = re.compile(r'(?:sk-|tvly-|tavily-|ghp_|gho_)[a-zA-Z0-9._-]+', re.I)
_PRIVATE_TEXT = re.compile(rf'''["']?\b{_PRIVATE}["']?\s*[:=].*''', re.I | re.S)
_PATH = re.compile(r'''(["'])(?:[A-Za-z]:[\\/]|/|\\\\)[^\r\n]*?\1|(?:[A-Za-z]:[\\/]|\\\\|(?<![\w/])/(?!/))[^\s"'<>]*''')
_STATE_FIELDS = ('world_time_iso', 'clock_mode', 'speed_multiplier', 'tick_count',
                 'global_weather', 'player_location_id', 'debug_mode', 'dry_run_mode',
                 'log_level', 'low_power_enabled')


def _text(value):
    value = _PRIVATE_TEXT.sub(_MASK, value)
    value = _ASSIGN.sub(lambda m: m[1] + _MASK, value)
    value = _BEARER.sub(lambda m: m[1] + _MASK, value)
    return _PATH.sub('[路径]', _PREFIX.sub(_MASK, value))


def _clean(value):
    if isinstance(value, dict):
        return {_text(k): _MASK if _SECRET_KEY.fullmatch(k) or _PRIVATE_KEY.fullmatch(k)
                else _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return _text(value) if isinstance(value, str) else value


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _readonly(*args, **kwargs):
    raise TypeError('日志记录只读')


class _FrozenDict(dict):
    __slots__ = ()

    def __new__(cls, values):
        result = dict.__new__(cls)
        dict.update(result, ((k, _freeze(v)) for k, v in values.items()))
        return result

    def __init__(self, values):
        pass  # 在 __new__ 填充槽位，重复调用 __init__ 也不会改动内容。

    __setitem__ = __delitem__ = __ior__ = _readonly
    clear = pop = popitem = setdefault = update = _readonly


class _DiagnosticRecord(_FrozenDict):
    """已脱敏且无需控制台转换通道绑定占位符的日志 DTO。"""
    __slots__ = ('_json_bytes',)
    __setattr__ = __delattr__ = _readonly


def encode_log_page(page, server_time_iso):
    # 缓存随 500 条环淘汰；需要另做绑定投影的记录只能编码控制台返回的公开副本。
    items = b','.join(record._json_bytes if type(record) is _DiagnosticRecord and record._json_bytes
                      else _json(record).encode('utf-8') for record in page['items'])
    metadata = {key: value for key, value in page.items() if key != 'items'}
    fields = _json(metadata).encode('utf-8')
    return (b'{"status":"ok","server_time_iso":' + _json(server_time_iso).encode('utf-8')
            + b',"data":' + fields[:-1] + b',"items":[' + items + b']}}')


class _FrozenList(list):
    __slots__ = ()

    def __new__(cls, values):
        result = list.__new__(cls)
        list.extend(result, map(_freeze, values))
        return result

    def __init__(self, values):
        pass

    __setitem__ = __delitem__ = __iadd__ = __imul__ = _readonly
    append = clear = extend = insert = pop = remove = reverse = sort = _readonly


def _freeze(value):
    if isinstance(value, dict):
        return _FrozenDict(value)
    if isinstance(value, list):
        return _FrozenList(value)
    return value


class _Row(NamedTuple):
    ts_iso: str
    level: str
    module: str
    trace_id: str
    search: tuple[str, ...]
    record: _FrozenDict


def tail_lines(path: str | Path, limit: int = 100) -> str:
    if limit < 1:
        return ''
    with Path(path).open('rb') as stream:
        pos = stream.seek(0, 2)
        blocks = []
        breaks = 0
        # 先读到文件头的剩余字节，再判断循环退出。小文件只走一次；
        # 多读一个换行以排除首块开头的半行，最后统一解码避免截断汉字。
        while pos and breaks <= limit:
            size = min(pos, 65536)
            pos -= size
            stream.seek(pos)
            block = stream.read(size)
            blocks.append(block)
            breaks += block.count(b'\n')
        lines = b''.join(reversed(blocks)).splitlines(keepends=True)
        return b''.join(lines[-limit:]).decode('utf-8')


class LogError(Exception):
    def __init__(self, status_code, code):
        super().__init__(code)
        self.status_code = status_code
        self.code = code


def _debug(debug_mode):
    if debug_mode is not True:
        raise LogError(403, 'DEBUG_MODE_REQUIRED')


class StructuredLogger:
    def __init__(self, data_dir: str | Path, host_logger=None, log_level='INFO'):
        self._lock = RLock()
        self._closed = False
        self._file = None
        self.path = Path(data_dir) / 'logs' / 'solaris.log.jsonl'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ring = deque(maxlen=500)
        self._ordered_rows = None
        self._host = host_logger
        self.set_log_level(log_level)

    def set_log_level(self, level):
        if level not in _LEVELS:
            raise ValueError('未知日志级别')
        with self._lock:
            self.log_level = level

    def _release(self):
        stream = getattr(self, '_file', None)
        if stream is not None and not stream.closed:
            try:
                stream.flush()
            finally:
                stream.close()

    def close(self):
        with getattr(self, '_lock', RLock()):
            self._closed = True
            self._release()

    def _open(self):
        if self._closed:
            raise RuntimeError('日志已关闭')
        if self._file is None or self._file.closed:
            self._file = self.path.open('ab')
        return self._file

    def _rotate(self):
        self._release()
        # 活动文件占一份，数字后缀只占四份；主动归档使用独立文件名。
        for i in range(4, 0, -1):
            src = self.path if i == 1 else self.path.with_suffix(f'.jsonl.{i-1}')
            if src.exists():
                src.replace(self.path.with_suffix(f'.jsonl.{i}'))

    def log(self, level, module, event, message, *, detail=None, trace_id='', traceback=''):
        self.write(LogRecord(ts_iso=datetime.now(_WALL_TIME).isoformat(), level=level,
                             module=module, event=event, message=message, detail=detail or {},
                             trace_id=trace_id or '', traceback=traceback or ''))

    def write(self, record: LogRecord):
        with self._lock:
            if self._closed:
                raise RuntimeError('日志已关闭')
            if _LEVELS.index(record.level) < _LEVELS.index(self.log_level):
                return
            item = _clean(record.model_dump(mode='json'))
            stamp = datetime.fromisoformat(record.ts_iso.replace('Z', '+00:00')).astimezone(_WALL_TIME)
            item['ts_iso'] = stamp.isoformat(timespec='microseconds')
            line = _json(item)
            data = (line + '\n').encode('utf-8')
            # 按最终 JSON 转义、UTF-8 编码和 LF 的总字节判断，等于上限仍可写。
            # 单条超限时用合法的短记录保留时间、级别和关联信息，绝不切半个 JSON。
            if len(data) > _MAX_BYTES:
                for key in ('module', 'trace_id', 'event', 'traceback'):
                    item[key] = item[key][:512]
                item.update(message='记录过大，正文已省略', detail={})
                line = _json(item)
                data = (line + '\n').encode('utf-8')
            search = tuple(s.casefold() for s in (item['message'], item['event'], _json(item['detail'])))
            # 通道绑定在控制台另有显示规则；包含它的记录仍走控制台的递归投影。
            record_type = _FrozenDict if '"channel_bindings":' in line else _DiagnosticRecord
            row = _Row(item['ts_iso'], item['level'], item['module'], item['trace_id'],
                       search, record_type(item))
            if record_type is _DiagnosticRecord:
                # 为普通记录复用已编码的行，大条目不再保留第二份正文。
                object.__setattr__(row.record, '_json_bytes', data if len(data) <= 16384 else None)
            stream = self._open()
            if stream.tell() + len(data) > _MAX_BYTES:
                self._rotate()
                stream = self._open()
            stream.write(data)
            stream.flush()
            self._ring.append(row)
            self._ordered_rows = None
            if self._host is not None:
                getattr(self._host, record.level.lower())(line)

    def _snapshot(self):
        if self._ordered_rows is None:
            self._ordered_rows = sorted(reversed(self._ring), key=lambda row: row.ts_iso, reverse=True)
        return self._ordered_rows

    @staticmethod
    def _errors(rows):
        now = datetime.now(_WALL_TIME)
        start = (now - timedelta(days=1)).isoformat(timespec='microseconds')
        end = now.isoformat(timespec='microseconds')
        return [row for row in rows if row.level == 'ERROR' and start <= row.ts_iso <= end]

    def query(self, *, debug_mode=False, level=None, module=None, trace_id=None, keyword=None,
              limit=100, **unknown):
        _debug(debug_mode)
        if isinstance(limit, str) and re.fullmatch(r'[0-9]{1,3}', limit):
            limit = int(limit)
        if (unknown or type(limit) is not int or not 1 <= limit <= 500
                or level is not None and level not in _LEVELS
                or any(v is not None and not isinstance(v, str) for v in (module, trace_id, keyword))):
            raise LogError(400, 'INVALID_REQUEST')
        needle = (keyword or '').casefold()
        with self._lock:
            rows = self._snapshot()
            try:
                size = self.path.stat().st_size
            except FileNotFoundError:
                size = 0
        if level is None and module is None and trace_id is None and not needle:
            items = [row.record for row in rows[:limit]]
        else:
            items = []
            for row in rows:
                if ((level is None or row.level == level) and (module is None or row.module == module)
                        and (trace_id is None or row.trace_id == trace_id)
                        and (not needle or needle in row.search[0] or needle in row.search[1]
                             or needle in row.search[2])):
                    items.append(row.record)
                    if len(items) == limit:
                        break
        return dict(items=items, recent_error_count=len(self._errors(rows)), log_file_size_bytes=size)

    def export_diagnostic_pack(self, *, world_state: WorldState, plugin_version: str,
                               enabled_modules: list[str], low_power_mode: bool,
                               effective_tick_interval_minutes: int, **unknown):
        _debug(world_state.debug_mode)
        if unknown:
            raise LogError(400, 'INVALID_REQUEST')
        summary = {k: getattr(world_state, k) for k in _STATE_FIELDS}
        summary.update(low_power_mode=low_power_mode, effective_tick_interval_minutes=effective_tick_interval_minutes)
        with self._lock:
            rows = self._snapshot()
        logs = [row.record for row in rows[:300]]
        traces = {}
        for item in logs:
            trace = item['trace_id']
            if trace:
                group = traces.setdefault(trace, dict(trace_id=trace, first_ts_iso='', last_ts_iso=item['ts_iso'], records=[]))
                group['first_ts_iso'] = item['ts_iso']
                group['records'].append(item)
        for group in traces.values():
            group['records'].reverse()
        errors = [row.record for row in self._errors(rows)]
        return dict(exported_at_iso=datetime.now(_WALL_TIME).isoformat(), plugin_version=_text(plugin_version),
                    world_state_summary=_clean(summary), manifest_summary=dict(contract_version='2.0', enabled_modules=_clean(enabled_modules)),
                    recent_logs=logs, recent_traces=list(traces.values()),
                    error_summary=dict(recent_error_count=len(errors), recent_errors=errors))

    def clear(self, *, debug_mode=False, archive=True, **unknown):
        _debug(debug_mode)
        if unknown or type(archive) is not bool:
            raise LogError(400, 'INVALID_REQUEST')
        with self._lock:
            if self._closed:
                raise RuntimeError('日志已关闭')
            name = None
            if archive and self.path.exists():
                self._release()
                stamp = datetime.now(_WALL_TIME).strftime('%Y%m%dT%H%M%S%f%z')
                target = self.path.with_name(f'solaris.{stamp}.{uuid4().hex}.jsonl')
                self.path.rename(target)
                try:
                    self._open()
                except OSError:
                    target.rename(self.path)
                    raise
                name = target.name
            count = len(self._ring)
            self._ring.clear()
            self._ordered_rows = None
            return dict(cleared_count=count, archived_file=name)
