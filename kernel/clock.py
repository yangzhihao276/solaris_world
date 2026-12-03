"""双时钟与天气演进的计算入口。

现实墙钟统一换算为东八区，供心跳、勿扰、闲置反哺、冷却和每日
配额使用。游戏世界日取自 world_time_iso，供剧情日结、日记和快照使用。
M7 管理计时、排程及墙钟基准，M4 管理推演、跨日通知和结算。这里的
计算只返回候选字段和调度依据，调用方在相应事务边界提交。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from random import Random

from .contracts import WEATHER_TYPES, WorldDayEndedPayload
from .models import LocationNode, WorldState

_WALL_TZ = timezone(timedelta(hours=8))


def _wall_now() -> datetime:
    """使用固定东八区偏移读取默认墙钟，避免依赖宿主本地时区。"""
    return datetime.now(_WALL_TZ)


def _to_wall_time(value: datetime) -> datetime:
    """拒绝无时区时间，避免把输入误按操作系统时区解释。"""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("现实时间必须带时区")
    return value.astimezone(_WALL_TZ)


@dataclass(frozen=True)
class HeartbeatSchedule:
    """现实调度所需的巡航状态、有效分钟数及常规心跳许可。"""

    low_power_mode: bool
    effective_tick_interval_minutes: int
    regular_heartbeat_enabled: bool


@dataclass(frozen=True)
class WorldClockAdvance:
    """单次推进的候选结果和要随世界时间保存的现实对齐基准。

    同日时 ended_world_date 为空，new_world_date 始终为推进后的日期。
    跨日时 ended_world_date 为推进前所在日，skipped_days 只计两个
    日期之间的完整日。相邻两日为 0，日期差为 N 时为 N - 1。
    """

    world_time_iso: str
    aligned_at: datetime
    day_changed: bool
    ended_world_date: str | None
    new_world_date: str
    skipped_days: int

    def day_ended_payload(
        self, trace_id: str, *, dry_run: bool = False,
    ) -> WorldDayEndedPayload | None:
        """为 M4 构造至多一条合并日结载荷，发布由正式结算流程负责。"""
        if self.ended_world_date is None:
            return None
        return WorldDayEndedPayload(
            ended_world_date=self.ended_world_date,
            new_world_date=self.new_world_date,
            skipped_days=self.skipped_days,
            trace_id=trace_id,
            dry_run=dry_run,
        )


@dataclass(frozen=True)
class RestartAlignment:
    """重启时的时间推进、常规排程依据和一次性补跑建议。"""

    advance: WorldClockAdvance
    schedule: HeartbeatSchedule
    should_run_catch_up_tick: bool


class WorldClock:
    """使用可注入墙钟计算现实规则与游戏时间推进。"""

    def __init__(self, now: Callable[[], datetime] = _wall_now) -> None:
        """默认以装配时间兼容 M1 对无活动记录的巡航起算口径。"""
        self._now = now
        self._started_at = self.wall_time()

    def wall_time(self, at: datetime | None = None) -> datetime:
        """返回东八区墙钟，单次业务计算可显式共用同一个采样时刻。"""
        return _to_wall_time(self._now() if at is None else at)

    def wall_date(self, *, at: datetime | None = None) -> str:
        """返回现实自然日的 YYYY-MM-DD 键，供数据库查询当日用量。"""
        return self.wall_time(at).date().isoformat()

    def quiet_hours_active(self, state: WorldState, *, at: datetime | None = None) -> bool:
        """勿扰包含起点、不含终点，结束早于开始时跨现实午夜，同值关闭。"""
        local_time = self.wall_time(at).time()
        start = time.fromisoformat(state.quiet_hours_start)
        end = time.fromisoformat(state.quiet_hours_end)
        if start > end:
            return local_time >= start or local_time < end
        return start <= local_time < end

    def idle_summary_due(
        self, state: WorldState, last_message_at: datetime, *, at: datetime | None = None,
    ) -> bool:
        """按最后一条玩家消息和现实闲置分钟判断是否达到反哺防抖时间。"""
        elapsed = self.wall_time(at) - self.wall_time(last_message_at)
        return elapsed >= timedelta(minutes=state.chat_idle_summary_minutes)

    def proactive_cooldown_remaining_minutes(
        self, state: WorldState, last_sent_at_iso: str | None, *, at: datetime | None = None,
    ) -> int:
        """按单角色最近一次真实送达的墙钟时间计算冷却余量，向上取整。"""
        now = self.wall_time(at)
        if not last_sent_at_iso:
            return 0
        last_sent = self.wall_time(datetime.fromisoformat(last_sent_at_iso))
        remaining = timedelta(minutes=state.proactive_cooldown_minutes) - (now - last_sent)
        return max(0, math.ceil(remaining.total_seconds() / 60))

    def heartbeat_schedule(
        self, state: WorldState, *, cruise_enabled_at: datetime | None = None,
        at: datetime | None = None,
    ) -> HeartbeatSchedule:
        """按与 M1 一致的闲置秒数及取整公式派生有效现实心跳间隔。

        有玩家记录时以该记录为基准。无记录且具备首次启用时刻时，由
        M7 传入该时刻（启动时可从持久化运行数据读取）。已有默认开启
        状态且缺少历史基准时，回退到装配时刻，与 ConsoleService 一致。
        巡航和暂停分别派生，暂停也会报告当前应使用的间隔。
        """
        now = self.wall_time(at)
        since = self._started_at if cruise_enabled_at is None else self.wall_time(cruise_enabled_at)
        if state.last_player_activity_at_iso:
            since = self.wall_time(datetime.fromisoformat(state.last_player_activity_at_iso))

        idle_seconds = (now - since).total_seconds()
        cruising = state.low_power_enabled and idle_seconds >= state.low_power_idle_hours * 3600
        interval = state.tick_interval_minutes
        if cruising:
            interval = min(1440, math.ceil(interval * state.low_power_multiplier))
        return HeartbeatSchedule(cruising, interval, state.clock_mode != "paused")

    def player_activity_patch(
        self, *, dry_run: bool = False, at: datetime | None = None,
    ) -> dict[str, str]:
        """为已确认的玩家活动生成局部补丁，演练返回空补丁。

        控制台显式操作、主动卡带的 chat.before_llm 订阅及其停用时的
        M7 兜底共用这一语义。绑定和玩家身份由调用方确认，轮询只读
        heartbeat_schedule。提交活动后用相同墙钟重新计算并排程。
        """
        if dry_run:
            return {}
        return {"last_player_activity_at_iso": self.wall_time(at).isoformat()}

    def advance(
        self, state: WorldState, *, last_aligned_at: datetime | None = None,
        at: datetime | None = None,
    ) -> WorldClockAdvance:
        """从上次已对齐的墙钟推进一次游戏时间，并合并所有跨日。

        无历史锚点时从当前墙钟开始记时。暂停只对齐墙钟基准，方便
        恢复时跳过暂停时长。若墙钟回拨，保留较晚的旧基准以免重复推进。
        切换模式或倍率时由 M7 先按旧档对齐，再应用新档。读档后用
        当前墙钟重建基准，避免把读档前的间隔算进恢复后的剧情。
        """
        now = self.wall_time(at)
        previous = self.wall_time(last_aligned_at) if last_aligned_at is not None else now
        aligned_at = max(previous, now)
        elapsed = aligned_at - previous

        old_time = datetime.fromisoformat(state.world_time_iso)
        new_time = old_time
        if state.clock_mode != "paused":
            rate = state.speed_multiplier if state.clock_mode == "accelerated" else 1
            new_time += elapsed * rate
        old_day = old_time.date()
        new_day = new_time.date()
        days_crossed = (new_day - old_day).days
        return WorldClockAdvance(
            world_time_iso=new_time.isoformat() if new_time != old_time else state.world_time_iso,
            aligned_at=aligned_at,
            day_changed=days_crossed > 0,
            ended_world_date=old_day.isoformat() if days_crossed else None,
            new_world_date=new_day.isoformat(),
            skipped_days=max(0, days_crossed - 1),
        )

    def align_after_restart(
        self, state: WorldState, *, last_aligned_at: datetime | None = None,
        cruise_enabled_at: datetime | None = None, at: datetime | None = None,
    ) -> RestartAlignment:
        """把停机期间经过的墙钟时间一次对齐，并给出至多一次补跑建议。

        达到当前有效现实间隔且常规心跳允许时才建议补跑。即使没到
        心跳间隔，游戏时间仍按当前模式对齐。M7 消费一次建议并随
        世界时间提交新基准。M4 消费同一份跨日结果，防止重复推进。
        """
        now = self.wall_time(at)
        advance = self.advance(state, last_aligned_at=last_aligned_at, at=now)
        schedule = self.heartbeat_schedule(state, cruise_enabled_at=cruise_enabled_at, at=now)
        interval = timedelta(minutes=schedule.effective_tick_interval_minutes)
        catch_up = (
            schedule.regular_heartbeat_enabled
            and last_aligned_at is not None
            and now - self.wall_time(last_aligned_at) >= interval
        )
        return RestartAlignment(advance, schedule, catch_up)


class WeatherEngine:
    """按调用方提供的候选值推进开放天气和节点异常，供推演使用。"""

    def __init__(self, rng: Random | None = None) -> None:
        """允许注入随机源，便于复现离线推演及天气候选选择。"""
        self._rng = rng if rng is not None else Random()

    def evolve_global(
        self, state: WorldState, *, candidates: Sequence[str] | None = None,
    ) -> WorldState:
        """返回全球天气候选状态，省略候选时沿用推荐值或保留当前扩展值。

        单个字符串表示指定一种天气。候选序列支持扩展值，空序列
        保留当前状态，重复候选可表达不同权重。
        """
        if candidates is None:
            candidates = WEATHER_TYPES if state.global_weather in WEATHER_TYPES else ()
        elif isinstance(candidates, str):
            candidates = (candidates,)
        if not candidates:
            return state
        return state.model_copy(update={"global_weather": self._rng.choice(candidates)})

    def evolve_location(
        self, node: LocationNode, *, weather_candidates: Sequence[str | None] = (),
        anomaly_candidates: Sequence[bool] = (),
    ) -> LocationNode:
        """分别选择局部天气和无音区状态，空候选序列保留对应字段。

        单个字符串表示指定一种局部天气。选中 None 可恢复跟随全球
        天气。导演可按节点数据提供无音区候选，允许风险升高后开启、
        回落后解除。
        """
        updates: dict[str, str | bool | None] = {}
        if isinstance(weather_candidates, str):
            weather_candidates = (weather_candidates,)
        if weather_candidates:
            updates["current_weather"] = self._rng.choice(weather_candidates)
        if anomaly_candidates:
            updates["tacet_anomaly"] = self._rng.choice(anomaly_candidates)
        return node.model_copy(update=updates) if updates else node

    @staticmethod
    def effective_weather(state: WorldState, node: LocationNode) -> str:
        """读取地点有效天气，仅 None 表示继承全球天气。"""
        return state.global_weather if node.current_weather is None else node.current_weather
