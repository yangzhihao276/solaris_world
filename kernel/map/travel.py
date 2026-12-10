"""统一移动入口。旅程固定地图版本，时间推进与业务持久化由调用方注入。"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Protocol
from uuid import uuid4

from .models import Journey, JourneyStatus, TravelResult, _world_datetime
from .routing import RouteOptions, RouteService

TravelCallback = Callable[[Journey], Awaitable[None] | None]
AdvanceClock = Callable[[float], Awaitable[None] | None]


class TravelHooks:
    """按注册顺序等待同步或异步回调，异常交由调用方的事务边界处理。"""

    def __init__(self) -> None:
        self._depart: list[TravelCallback] = []
        self._arrive: list[TravelCallback] = []

    def on_depart(self, callback: TravelCallback) -> None:
        self._depart.append(callback)

    def on_arrive(self, callback: TravelCallback) -> None:
        self._arrive.append(callback)

    async def emit_depart(self, journey: Journey) -> None:
        await self._emit(self._depart, journey)

    async def emit_arrive(self, journey: Journey) -> None:
        await self._emit(self._arrive, journey)

    @staticmethod
    async def _emit(callbacks: list[TravelCallback], journey: Journey) -> None:
        for callback in tuple(callbacks):
            result = callback(journey)
            if inspect.isawaitable(result):
                await result


class TravelPolicy(Protocol):
    """策略决定状态流转、世界钟推进及对应回调的触发时机。"""

    async def execute(
        self, journey: Journey, *, advance_clock: AdvanceClock | None, hooks: TravelHooks,
    ) -> TravelResult: ...


class InstantAdvanceTimePolicy:
    """方案 B，依次通知出发、推进世界分钟并通知到达。"""

    async def execute(
        self, journey: Journey, *, advance_clock: AdvanceClock | None, hooks: TravelHooks,
    ) -> TravelResult:
        departing = journey.model_copy(update={"status": JourneyStatus.IN_TRANSIT})
        await hooks.emit_depart(departing)
        if advance_clock is not None:
            advanced = advance_clock(journey.route.total_minutes)
            if inspect.isawaitable(advanced):
                await advanced
        completed = journey.model_copy(update={
            "status": JourneyStatus.COMPLETED, "arrived_at": journey.eta_at,
        })
        await hooks.emit_arrive(completed)
        return TravelResult(journey=completed)


class TravelService:
    """异步计算并执行旅程，支持将回调与世界钟操作接入同一业务事务。"""

    def __init__(
        self, route_service: RouteService, policy: TravelPolicy | None = None,
        hooks: TravelHooks | None = None,
    ) -> None:
        self.route_service = route_service
        self.policy = policy if policy is not None else InstantAdvanceTimePolicy()
        self.hooks = hooks if hooks is not None else TravelHooks()

    async def travel(
        self, actor_id: str, origin_id: str, destination_id: str, departed_at: str, *,
        route_options: RouteOptions | None = None, advance_clock: AdvanceClock | None = None,
        hooks: TravelHooks | None = None,
    ) -> TravelResult:
        """departed_at 沿用 WorldState.world_time_iso 的带 +08:00 偏移字符串。

        可选推进器接收世界分钟数。调用方可提供本次回调，在提交后转发通知。
        """
        route = self.route_service.find_route(origin_id, destination_id, route_options)
        eta = _world_datetime(departed_at) + timedelta(minutes=route.total_minutes)
        journey = Journey(
            journey_id=uuid4().hex, actor_id=actor_id, origin_id=origin_id,
            destination_id=destination_id, route=route, map_version=route.map_version,
            departed_at=departed_at, eta_at=eta.isoformat(),
        )
        return await self.policy.execute(journey, advance_clock=advance_clock, hooks=hooks or self.hooks)
