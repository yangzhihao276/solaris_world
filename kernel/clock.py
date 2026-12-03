"""现实墙钟供 M7 排程，游戏日历供 M4 结算。这里不创建任务或发布事件。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil
from random import Random

from .contracts import WEATHER_TYPES
from .models import LocationNode, WorldState


TZ = timezone(timedelta(hours=8))


def _local(value: datetime | str) -> datetime:
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    if stamp.utcoffset() is None:
        raise ValueError('墙钟时间须包含时区')
    return stamp.astimezone(TZ)


@dataclass(frozen=True)
class AdvanceResult:
    world_time_iso: str
    wall_at_iso: str
    day_changed: bool
    ended_world_date: str
    new_world_date: str
    skipped_days: int
    catch_up_due: bool


class WorldClock:
    """每个世界一个实例。now 返回带时区的 datetime，tick_running 可接调度锁的 locked。"""

    def __init__(self, now=lambda: datetime.now(TZ), *, tick_running=lambda: False):
        self._now = now
        self._tick_running = tick_running
        self._started = self.now()

    def now(self):
        return _local(self._now())

    def wall_date(self):
        """现实自然日的配额键。SQLite 的 count_proactive_today 可直接传 now()。"""
        return self.now().date().isoformat()

    def quiet_hours_active(self, world: WorldState):
        minute = self.now().strftime('%H:%M')
        start, end = world.quiet_hours_start, world.quiet_hours_end
        # 左闭右开。跨午夜拆成晚、早两段，起止相同自然得到空区间。
        if start > end:
            return minute >= start or minute < end
        return start <= minute < end

    def cooldown_remaining_minutes(self, world: WorldState, last_sent_at):
        if not last_sent_at:
            return 0
        deadline = _local(last_sent_at) + timedelta(minutes=world.proactive_cooldown_minutes)
        return max(0, ceil((deadline - self.now()).total_seconds() / 60))

    def chat_idle_deadline(self, world: WorldState, last_message_at):
        """M7 按绑定会话保存截止点，每条新消息用新的接收时刻重新计算。"""
        return _local(last_message_at) + timedelta(minutes=world.chat_idle_summary_minutes)

    def clock_status(self, world, now=None):
        """M1 console 的只读回调。首次启用基点独立于真实玩家活动记录。"""
        world = WorldState.model_validate(world)
        wall = self.now() if now is None else _local(now)
        runtime = world.ext.get('clock', {}).get('runtime', {})
        since = world.last_player_activity_at_iso or runtime.get('enabled_at_iso')
        idle = wall - (_local(since) if since else self._started)
        low = world.low_power_enabled and idle >= timedelta(hours=world.low_power_idle_hours)
        interval = world.tick_interval_minutes
        if low:
            interval = min(1440, ceil(interval * world.low_power_multiplier))
        return dict(tick_running=self._tick_running(), low_power_mode=low,
                    effective_tick_interval_minutes=interval)

    def next_heartbeat(self, world, now=None):
        world = WorldState.model_validate(world)
        if world.clock_mode == 'paused':
            return None
        wall = self.now() if now is None else _local(now)
        minutes = self.clock_status(world, wall)['effective_tick_interval_minutes']
        return wall + timedelta(minutes=minutes)

    async def player_activity(self, update_world_state, reschedule):
        """绑定私聊订阅方、停用卡带时的薄壳兜底、显式操作共用此入口。

        注入 SQLite 的字段级更新及宿主的异步重排回调。先提交，再按返回的最新
        模式通知宿主替换旧闹钟；None 表示保持暂停。轮询与纯演练只调用只读接口。
        """
        wall = self.now()
        world = await update_world_state(last_player_activity_at_iso=wall.isoformat())
        await reschedule(self.next_heartbeat(world, wall))

    def advance(self, world, now=None):
        """从上次成功提交的墙钟检查点推进。在切换模式/倍率之前先按旧配置结算。

        无检查点的旧存档不能从剧情日期反推停机时长，首次只建立基准。墙钟回拨时
        保留原检查点，避免恢复后把同一段时间重复计入。暂停照样消费墙钟时间。
        """
        world = WorldState.model_validate(world)
        wall = self.now() if now is None else _local(now)
        runtime = world.ext.get('clock', {}).get('runtime', {})
        previous = _local(runtime.get('wall_at_iso', wall))
        wall = max(wall, previous)
        elapsed = wall - previous
        start = _local(world.world_time_iso)
        speed = {'paused': 0, 'realtime': 1, 'accelerated': world.speed_multiplier}[world.clock_mode]
        end = start + elapsed * speed
        days = (end.date() - start.date()).days
        # ended 是推进前所属游戏日。跨一日没有略过的中间日，跨 N 日略过 N-1。
        # 同日保留两端日期且 day_changed=False；M4 只在 True 时消费一次。
        interval = self.clock_status(world, wall)['effective_tick_interval_minutes']
        return AdvanceResult(end.isoformat(), wall.isoformat(), days > 0,
                             start.date().isoformat(), end.date().isoformat(), max(0, days - 1),
                             bool(speed and elapsed >= timedelta(minutes=interval)))

    async def align(self, world, update_world_state):
        """M7 启动及正常对齐共用，调用方持共享调度锁，传锁内最新状态。

        时间和锚点经同一次 SQLite 更新提交。宿主仅在返回 catch_up_due 时补一次。
        首次装配、巡航开关变更时也应对齐以保存启用时刻。读档后应在恢复调度前
        重新建立墙钟检查点。只读演练用 advance，不提交候选结果。
        """
        world = WorldState.model_validate(world)
        result = self.advance(world)
        ext = world.ext.copy()
        namespace = ext.get('clock', {}).copy()
        runtime = namespace.get('runtime', {}).copy()
        runtime['wall_at_iso'] = result.wall_at_iso
        if world.low_power_enabled:
            runtime.setdefault('enabled_at_iso', result.wall_at_iso)
        else:
            runtime.pop('enabled_at_iso', None)
        namespace['runtime'] = runtime
        ext['clock'] = namespace
        await update_world_state(world_time_iso=result.world_time_iso, ext=ext)
        return result


def effective_weather(global_weather: str, location: LocationNode) -> str:
    return location.current_weather or global_weather


def advance_weather(world: WorldState, locations, *, rng: Random, weather_types=WEATHER_TYPES):
    """一次推演生成全局天气和地点候选状态，M4 决定提交还是预览。

    候选集可由世界包扩展，旧天气在未转变时原样保留。无局部覆盖的节点继续
    跟随全局；局部天气可消散。无音区按有效天气波动，尊重地点的手动字段锁。
    """
    weather = world.global_weather
    if weather_types and rng.random() < 0.25:
        weather = rng.choice(weather_types)
    updated = []
    for location in locations:
        local = location.current_weather
        if 'current_weather' not in location.locked_fields and rng.random() < 0.15:
            local = rng.choice((*weather_types, None))
        anomaly = location.tacet_anomaly
        if 'tacet_anomaly' not in location.locked_fields and rng.random() < 0.25:
            anomaly = (local or weather) in ('retroact_rain', 'tacet_storm') or rng.random() < 0.1
        updated.append(location.model_copy(update=dict(current_weather=local, tacet_anomaly=anomaly)))
    return weather, updated
