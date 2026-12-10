"""按地图目录和通行选项查找确定性的最短路线。"""

from __future__ import annotations

from collections import defaultdict
from heapq import heappop, heappush
from itertools import combinations

from .catalog import MapCatalog
from .models import MapEdge, RoutePlan, RouteStep, _MapModel


class RouteError(ValueError):
    """路线请求无法完成。"""


class UnknownBeaconError(RouteError):
    """请求中的官方信标 ID 不存在。"""


class RouteNotFoundError(RouteError):
    """在指定通行条件下，目的地不可达。"""


class RouteOptions(_MapModel):
    """默认启用中枢互传、换层，并将待核边暂按双向通行处理。

    显式设置 include_unverified=False 可排除待核边。
    unlocked_conditions 使用总表的完整解锁文本。中枢通用互传独立于剧情边条件。
    """

    include_unverified: bool = True
    unlocked_conditions: frozenset[str] = frozenset()
    ignore_unlock_requirements: bool = False
    allow_hub_teleport: bool = True
    allow_floor_change: bool = True


_DEFAULT_OPTIONS = RouteOptions()


def _explicit_step(edge: MapEdge, from_id: str, to_id: str) -> RouteStep:
    return RouteStep(
        edge_id=edge.edge_id, from_id=from_id, to_id=to_id, world_minutes=edge.world_minutes,
        kind=edge.kind, mode=edge.mode, verified=edge.verified, unlock_condition=edge.unlock_condition,
    )


def _allowed(step: RouteStep, options: RouteOptions) -> bool:
    return (
        (step.kind != "hub_teleport" or options.allow_hub_teleport)
        and (step.kind != "floor_change" or options.allow_floor_change)
        and (step.verified or options.include_unverified)
        and (
            not step.unlock_condition or options.ignore_unlock_requirements
            or step.unlock_condition in options.unlocked_conditions
        )
    )


class RouteService:
    """保留显式剧情连接，按分区规则补充独立的中枢互传连接。"""

    def __init__(self, catalog: MapCatalog) -> None:
        self._catalog = catalog
        adjacency: dict[str, list[RouteStep]] = defaultdict(list)
        for edge in catalog.list_edges():
            adjacency[edge.from_id].append(_explicit_step(edge, edge.from_id, edge.to_id))
            if not edge.one_way:
                adjacency[edge.to_id].append(_explicit_step(edge, edge.to_id, edge.from_id))

        self._pair_count = 0
        rule = catalog.travel_config.hub_teleport
        hubs = sorted(catalog.list_hub_nodes(), key=lambda node: node.kuro_id)
        for first, second in combinations(hubs, 2):
            if first.unit == second.unit:
                continue
            self._pair_count += 1
            edge_id = f"hub_teleport:{first.kuro_id}:{second.kuro_id}"
            for origin, destination in ((first, second), (second, first)):
                adjacency[origin.kuro_id].append(RouteStep(
                    edge_id=edge_id, from_id=origin.kuro_id, to_id=destination.kuro_id,
                    world_minutes=rule.minutes, kind="hub_teleport", mode=("传送",),
                ))

        # 每个目标的候选先按耗时排序，等时优先使用可通行的总表路径。
        self._adjacency = {
            origin: tuple(sorted(steps, key=lambda step: (
                step.to_id, step.world_minutes, step.kind == "hub_teleport", step.edge_id,
            )))
            for origin, steps in adjacency.items()
        }

    @property
    def catalog(self) -> MapCatalog:
        return self._catalog

    @property
    def map_version(self) -> str:
        return self._catalog.version

    def hub_teleport_pair_count(self) -> int:
        """返回通用规则覆盖的无向中枢对数。"""
        return self._pair_count

    def _require_node(self, node_id: str) -> None:
        if self._catalog.get_node(node_id) is None:
            raise UnknownBeaconError(f"未知信标 kuro_id {node_id!r}")

    def _neighbors(
        self, node_id: str, options: RouteOptions,
        intra_hub_edges: dict[str, tuple[RouteStep, ...]] | None = None,
        *, allow_teleport: bool = True, intra_unit_teleport_only: bool = False,
        required_unit: str | None = None,
    ) -> tuple[RouteStep, ...]:
        selected: dict[str, RouteStep] = {}
        for step in (*self._adjacency.get(node_id, ()), *((intra_hub_edges or {}).get(node_id, ()))):
            if not allow_teleport and step.kind == "hub_teleport":
                continue
            if intra_unit_teleport_only and step.kind == "hub_teleport":
                source, target = self._catalog.get_node(step.from_id), self._catalog.get_node(step.to_id)
                if (not step.edge_id.startswith("HUB-INTRA-") or source is None or target is None
                        or source.unit != target.unit
                        or (required_unit is not None and source.unit != required_unit)):
                    continue
            if step.to_id not in selected and _allowed(step, options):
                selected[step.to_id] = step
        return tuple(selected.values())

    def get_neighbors(self, node_id: str, options: RouteOptions | None = None) -> tuple[RouteStep, ...]:
        """按目标官方 ID 排序，每个目标返回一条最快的可用直连。"""
        self._require_node(node_id)
        return self._neighbors(node_id, options if options is not None else _DEFAULT_OPTIONS)

    def find_route(
        self, origin_id: str, destination_id: str, options: RouteOptions | None = None,
    ) -> RoutePlan:
        """按世界分钟求最短路线，同耗时优先步数较少；单次路线最多使用一次中枢互传。

        未知端点抛出 UnknownBeaconError，不可达抛出 RouteNotFoundError。
        合法同点路线保留一个节点，耗时为零且步骤为空。
        """
        self._require_node(origin_id)
        self._require_node(destination_id)
        options = options if options is not None else _DEFAULT_OPTIONS
        origin = self._catalog.get_node(origin_id)
        destination = self._catalog.get_node(destination_id)
        same_unit = origin.unit == destination.unit

        def search(
        *, allow_teleport: bool, intra_hub_edges=None, intra_unit_teleport_only: bool = False,
        required_unit: str | None = None,
        ) -> RoutePlan | None:
            initial_state = (origin_id, False)
            best = {initial_state: (0.0, 0)}
            previous: dict[tuple[str, bool], tuple[tuple[str, bool], RouteStep]] = {}
            queue = [(0.0, 0, origin_id, False)]
            while queue:
                minutes, hops, current, used_hub_teleport = heappop(queue)
                state = (current, used_hub_teleport)
                if best[state] != (minutes, hops):
                    continue
                if current == destination_id:
                    steps = []
                    while state != initial_state:
                        state, step = previous[state]
                        steps.append(step)
                    steps.reverse()
                    return RoutePlan(
                        origin_id=origin_id, destination_id=destination_id, map_version=self.map_version,
                        total_minutes=minutes, steps=tuple(steps),
                        node_ids=(origin_id, *(step.to_id for step in steps)),
                    )
                for step in self._neighbors(
                    current, options, intra_hub_edges,
                    allow_teleport=allow_teleport,
                    intra_unit_teleport_only=intra_unit_teleport_only,
                    required_unit=required_unit,
                ):
                    next_used_hub_teleport = used_hub_teleport or step.kind == "hub_teleport"
                    if used_hub_teleport and step.kind == "hub_teleport":
                        continue
                    next_state = (step.to_id, next_used_hub_teleport)
                    cost = (minutes + step.world_minutes, hops + 1)
                    if next_state not in best or cost < best[next_state]:
                        best[next_state] = cost
                        previous[next_state] = (state, step)
                        heappush(queue, (*cost, *next_state))
            return None

        if same_unit:
            plan = search(allow_teleport=False)
            if plan is not None:
                return plan
            if options.allow_hub_teleport:
                hubs = sorted((n for n in self._catalog.list_hub_nodes() if n.unit == origin.unit),
                              key=lambda node: node.kuro_id)
                intra: dict[str, list[RouteStep]] = defaultdict(list)
                rule = self._catalog.travel_config.hub_teleport
                for first, second in combinations(hubs, 2):
                    for source, target in ((first, second), (second, first)):
                        intra[source.kuro_id].append(RouteStep(
                            edge_id=f"HUB-INTRA-{source.kuro_id}-{target.kuro_id}",
                            from_id=source.kuro_id, to_id=target.kuro_id,
                            world_minutes=rule.minutes, kind="hub_teleport", mode=("传送",),
                        ))
                plan = search(
                    allow_teleport=True,
                    intra_hub_edges={k: tuple(v) for k, v in intra.items()},
                    intra_unit_teleport_only=True,
                    required_unit=origin.unit,
                )
                if plan is not None:
                    return plan
        else:
            plan = search(allow_teleport=True)
            if plan is not None:
                return plan
        raise RouteNotFoundError(f"信标 {origin_id!r} 无法到达 {destination_id!r}")

    def can_reach(self, origin_id: str, destination_id: str, options: RouteOptions | None = None) -> bool:
        """已知端点不可达时返回 False，未知端点仍报错。"""
        try:
            self.find_route(origin_id, destination_id, options)
        except RouteNotFoundError:
            return False
        return True
