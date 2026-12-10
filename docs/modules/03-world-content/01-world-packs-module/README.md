# M3.1 · 世界内容包卡带

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 归属 | [M3 世界内容包与内容编译器](../README.md) · Layer 2 · 阶段 3 |
| 依赖与并行 | M1、M2 验收后开始；可与 M3.2、M3.3 并行，M3.3 最终使用本任务的加载入口验证 |
| 命名空间 | `world_packs` |
| 导航 | [模块任务总索引](../../README.md) |

## 2. 引用材料与路径清单

先读[协作分工规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)、[接口契约](../../../arch/03_API_CONTRACT.md)和[会话手册的全局调度与验收准则](../../../arch/05_SESSION_PLAYBOOK.md)。前置任务参见 [M1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[结构化日志](../../01-kernel-core/03-logger/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[M2 模型路由](../../02-kernel-runtime/02-llm-router/README.md)。

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 前置：模型与契约 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 前置：数据库、注册表与日志 | `../../../../kernel/database.py`、`../../../../kernel/registry.py`、`../../../../kernel/logger.py` | `kernel/database.py`、`kernel/registry.py`、`kernel/logger.py` |
| 前置：M3 公共参考（模型路由、卡带基类） | `../../../../kernel/llm_router.py`、`../../../../modules/base.py` | `kernel/llm_router.py`、`modules/base.py` |
| 导入输入 | `../../../../world_packs/`、`../../../../maps/` | `world_packs/`、`maps/` |
| 产出：内容包卡带 | `../../../../modules/mod_world_packs.py` | `modules/mod_world_packs.py` |
| 规划验证文件（由主线程协调，获准才入库） | `../../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

## 3. 实施提示词

```text
按 AGENTS.md 实施世界内容包卡带。读取地图数据契约与 API 契约，使用已验证的版本目录。核对地图播种与增量同步、9 份首发 JSON、初始关系、只读地理字段和人工锁、角色绑定事务及脱敏导出。用当前测试覆盖实库导入与错误处理。
```

## 4. 详细功能规格与防踩坑红线

1. **首次播种与同步**。通过 `MapSeedAdapter` 将选定目录投影为分区和地点，`sync_map_catalog_to_db` 在事务中首次导入 9 份首发 JSON 并检查角色、家园、默认地点及序幕引用。旧拓扑存档在同一事务清空并重建。`beacon_v3` 后续版本同步投影变化，保留剧情进度与历史行程。
2. **默认地点与回退**。新世界需要 `DEFAULT_LOCATION_ID` 和首发内容引用全部有效。后续若信标退役，按安全点优先、其次安全枢纽的稳定顺序回退失效的玩家位置、家园和角色位置，记录警告。重导使用 `INSERT OR IGNORE` 保留同键关系和适用的人工字段锁。
3. **绑定事务。** 保存或启用 `channel_bindings` 时，内核按 `(channel_type, 非空 bound_session_umo)` 先查同角色数组内重复（含启用和停用项），再查跨角色启用绑定冲突（停用不占跨角色名额）。任一冲突返回 `409 SESSION_BINDING_CONFLICT`，原绑定完整保留，不静默去重。每角色最多启用一个 `is_primary=True` 的主绑定；多个启用主绑定为 `400 INVALID_CHANNEL_BINDING`。`***已配置***` 按 `(channel_type, bound_session_umo)` 匹配原密钥；会话为空时改用 `(channel_type, bot_uid, target_id)` 唯一匹配，不能唯一匹配则拒绝，禁止按数组索引复用密钥。
4. **手动关系写入。** 只允许 `角色 → PLAYER_ID` 或 `角色 A → 角色 B`，拒绝玩家反向边与自环。走内核手动赋值入口，更新传入字段和 `updated_at`；不应用推演/反哺的增量限幅，也不根据数值自动升降档。成功后由内核发布关系变更，不由卡带直接写表或重复广播。
5. **生命周期。** 实现幂等 `async def teardown(self) -> None`，对称撤销本卡带 `setup()` 的注册与订阅并释放自有资源；部分启动失败也能清理，不关闭借用的内核服务。
6. **路由。** `web_routes()` 返回以下 `RouteSpec`；相对 `path` 不含开头斜杠或命名空间，薄壳拼接 `console/mod/world_packs/`。handler 用 `async (params, body) -> (status, dict)`，不引入 AstrBot HTTP 对象。共享 DTO、默认值、统一错误与递归脱敏以 [API 契约第一节及第三节 §1](../../../arch/03_API_CONTRACT.md#1-世界内容包world_packs) 为准。

| 方法与 `path` | 请求 | 成功 `data` | 专用错误 |
|---|---|---|---|
| `POST region/save` | `id` 与分区资料补丁。地图源底图只读 | `{region: RegionPack}` | `400 INVALID_REGION`、`404 ASSET_NOT_FOUND`、`409 MAP_SOURCE_READ_ONLY` |
| `POST location/save` | 单项或 `{locations: LocationPatch[]}`。地图源信标支持显示和场景字段，自定义地点须提供 `id/x/y` | `{locations: LocationNode[]}`，顺序与输入一致 | `400 INVALID_LOCATION`、`404 REGION_NOT_FOUND`、`404 LOCATION_NOT_FOUND`、`409 MAP_SOURCE_READ_ONLY` |
| `POST location/delete` | `{location_id: string}`，用于自定义地点 | `{deleted_id: string, removed_relations_count: int}` | `400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 LOCATION_IN_USE`、`409 MAP_SOURCE_READ_ONLY` |
| `POST character/save` | `{id: string, visual?: Partial<VisualProfile>, channel_bindings?: Partial<ChannelBinding>[]} & Partial<Omit<CharacterProfile, "id" \| "visual" \| "channel_bindings" \| "locked_fields">>`；创建须 `name/personality/visual.danbooru_name_hint` | `{character: CharacterProfile}`（人工变更入锁；`api_key` 仅返回 `""` 或 `"***已配置***"`） | `400 INVALID_CHARACTER`、`400 INVALID_CHANNEL_BINDING`、`404 LOCATION_NOT_FOUND`、`409 SESSION_BINDING_CONFLICT` |
| `POST relation/save` | `{source_id: string, target_id: string, stage?: Stage, affinity?: int, trust?: int, tags?: string[], impression?: string}`；至少一项可编辑字段；`affinity/trust` 范围 `0..100` | `{relation: RelationEdge}`；写入 `affinity` / `impression`，返回 `affection` / `latest_impression` | `400 INVALID_RELATION`、`404 CHARACTER_NOT_FOUND` |
| `GET export` | 无 Query | `{schema_version: "2.0", exported_at_iso: Iso, player_profile: PlayerProfile, regions: RegionPack[], locations: LocationNode[], characters: CharacterProfile[], relations: RelationEdge[], story_arcs: StoryArc[]}` | 无专用错误码，遵循统一停用/`500` 规则 |

- 单条和批量地点补丁共用事务校验。地图源信标的分区、坐标、类型、邻接及地理扩展属性只读。删除自定义地点时原子清理邻接，并检查玩家、家园与角色的活动引用。
- 更新只写传入字段；`character/save` 的 `visual` 按字段合并，传入数组/字典整体替换，`channel_bindings: []` 清空所有绑定，缺省 `is_primary=false`。`current_location_id` 必须有效，三个状态分值均为 `0..100`。
- 导出聚合当前数据库的世界内容和地图投影，角色绑定返回空数组，关系按 `(source_id, target_id)` 升序。`asset://` 作为引用返回，地图资源经 `maps/` 交付。

## 5. DoD 验收清单

- [ ] 实库校验 9 份世界包、信标引用与初始关系，覆盖失败回滚、旧世界清空及同体系保留剧情的增量同步。
- [ ] 核对地图源字段保护、自定义地点单条与批量保存、删除引用约束，以及绑定冲突、主绑定和掩码保留。
- [ ] 六条 `RouteSpec` 逐条核对请求、成功 `data` 和专用错误；关系方向、手工赋值投影和提交后单点广播正确；导出含 `relations`、排序与嵌套/扁平视图一致、绑定为空且无凭据或日志泄露。联验 [M3 汇总 DoD](../README.md) 的编译审批锁，不调用编译器私有实现。
- [ ] 测试部分 `setup()` 失败与重复 `teardown()`，确认无本卡带的注册、订阅或自有资源残留。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.1 世界内容包热加载与编辑路由`，使用 M3 Milestone/Labels 并标注 M1、M2 前置。PR 仅含卡带实现与经批准的验证文件，列出路由覆盖和绑定冲突实证；先合 M1、M2，再合本任务，之后联验 [首发数据包](../03-starter-packs-data/README.md)和[内容编译器](../02-content-compiler/README.md)。不含内部审阅文本，附建议合并顺序；云端推送需先经用户审阅确认。
