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
| 导入输入（由 M3.3 提供） | `../../../../world_packs/**` | `world_packs/**` |
| 产出：内容包卡带 | `../../../../modules/mod_world_packs.py` | `modules/mod_world_packs.py` |
| 规划验证文件（由主线程协调，获准才入库） | `../../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

## 3. 实施提示词

```text
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M3.1。确认 M1、M2 已验收；先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README，以及前置内核和 modules/base.py。只写 modules/mod_world_packs.py；首发数据和微内核只读，共享测试文件须经用户批准且由主线程协调。继承 WorldModule，实现 setup()/teardown()，声明 route_namespace="world_packs" 及全部 6 条 RouteSpec；按本页导入并校验首发 11 份 JSON，首次事务写入 relations.json，重导不覆盖动态关系。覆盖默认地点回退、人工字段锁、地图单/批保存、角色绑定事务检查与主绑定、原子关系微调及脱敏导出。按本页 DoD 离线留证，动态控内存 <90%；关键处写详细中文注释，禁止同层导入和按角色 ID 分支。未经用户审阅确认不推送 GitHub、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **导入与热加载。** 首发共 **11 份 JSON**：2 份大区、6 份角色、`player.json`、`arcs/prologue_arrival.json`、`world_packs/relations.json`。逐文件用内核 Pydantic 模型强校验，统一检查跨文件 ID、地点、邻接及角色端点。关系文件为 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`，首次随整包在同一导入事务写入。幂等重导按有向键 `(source_id, target_id)` 执行 `INSERT OR IGNORE`，不覆盖任何已演化的边；其他实体保护已有 `locked_fields`。校验失败给出中文定位，不提交部分导入。
2. **默认地点兜底。** 若当前包不含 `WorldState.player_location_id`，或缺角色的默认地点（首发为 `jinzhou_safehouse`），按稳定加载顺序选择首个可用 `safehouse` 或 `hub` 并记录中文警告，包含原地点与回退地点。没有可用安全屋/枢纽时报告校验失败，不保存悬空位置；不覆盖仍有效的当前位置。
3. **绑定事务。** 保存或启用 `channel_bindings` 时，内核按 `(channel_type, 非空 bound_session_umo)` 先查同角色数组内重复（含启用和停用项），再查跨角色启用绑定冲突（停用不占跨角色名额）。任一冲突返回 `409 SESSION_BINDING_CONFLICT`，原绑定完整保留，不静默去重。每角色最多启用一个 `is_primary=True` 的主绑定；多个启用主绑定为 `400 INVALID_CHANNEL_BINDING`。`***已配置***` 按 `(channel_type, bound_session_umo)` 匹配原密钥；会话为空时改用 `(channel_type, bot_uid, target_id)` 唯一匹配，不能唯一匹配则拒绝，禁止按数组索引复用密钥。
4. **手动关系写入。** 只允许 `角色 → PLAYER_ID` 或 `角色 A → 角色 B`，拒绝玩家反向边与自环。走内核手动赋值入口，更新传入字段和 `updated_at`；不应用推演/反哺的增量限幅，也不根据数值自动升降档。成功后由内核发布关系变更，不由卡带直接写表或重复广播。
5. **生命周期。** 实现幂等 `async def teardown(self) -> None`，对称撤销本卡带 `setup()` 的注册与订阅并释放自有资源；部分启动失败也能清理，不关闭借用的内核服务。
6. **路由。** `web_routes()` 返回以下 `RouteSpec`；相对 `path` 不含开头斜杠或命名空间，薄壳拼接 `console/mod/world_packs/`。handler 用 `async (params, body) -> (status, dict)`，不引入 AstrBot HTTP 对象。共享 DTO、默认值、统一错误与递归脱敏以 [API 契约第一节及第三节 §1](../../../arch/03_API_CONTRACT.md#1-世界内容包world_packs) 为准。

| 方法与 `path` | 请求 | 成功 `data` | 专用错误 |
|---|---|---|---|
| `POST region/save` | `{id: string} & Partial<Omit<RegionPack, "id" \| "locations" \| "locked_fields">>`；创建须 `name`；本地底图引用须存在 | `{region: RegionPack}`（含当前地点；人工变更并入 `locked_fields`） | `400 INVALID_REGION`、`404 ASSET_NOT_FOUND` |
| `POST location/save` | 单条 `LocationPatch` 或非空 `{locations: LocationPatch[]}`，不得混用。`LocationPatch` 必填 `id/x/y`，其余 `LocationNode` 字段可选且不接 `locked_fields`；创建另须 `region_id/name/atmosphere` | `{locations: LocationNode[]}`（与输入同序；单条也回数组；人工变更入锁） | `400 INVALID_LOCATION`、`404 REGION_NOT_FOUND`、`404 LOCATION_NOT_FOUND` |
| `POST location/delete` | `{location_id: string}` | `{deleted_id: string, removed_relations_count: int}`（计删去的入/出地图邻接引用，不计人物关系边） | `400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 LOCATION_IN_USE` |
| `POST character/save` | `{id: string, visual?: Partial<VisualProfile>, channel_bindings?: Partial<ChannelBinding>[]} & Partial<Omit<CharacterProfile, "id" \| "visual" \| "channel_bindings" \| "locked_fields">>`；创建须 `name/personality/visual.danbooru_name_hint` | `{character: CharacterProfile}`（人工变更入锁；`api_key` 仅返回 `""` 或 `"***已配置***"`） | `400 INVALID_CHARACTER`、`400 INVALID_CHANNEL_BINDING`、`404 LOCATION_NOT_FOUND`、`409 SESSION_BINDING_CONFLICT` |
| `POST relation/save` | `{source_id: string, target_id: string, stage?: Stage, affinity?: int, trust?: int, tags?: string[], impression?: string}`；至少一项可编辑字段；`affinity/trust` 范围 `0..100` | `{relation: RelationEdge}`；写入 `affinity` / `impression`，返回 `affection` / `latest_impression` | `400 INVALID_RELATION`、`404 CHARACTER_NOT_FOUND` |
| `GET export` | 无 Query | `{schema_version: "2.0", exported_at_iso: Iso, player_profile: PlayerProfile, regions: RegionPack[], locations: LocationNode[], characters: CharacterProfile[], relations: RelationEdge[], story_arcs: StoryArc[]}` | 无专用错误码，遵循统一停用/`500` 规则 |

- `location/save` 坐标为 `0..100` 的有限值；整批按候选最终状态校验，可以引用同批新建节点。任一行失败整批回滚，中文提示定位 `locations[i]`（零基）、节点 ID（若有）及字段。`location/delete` 原子清理节点与邻接，玩家位置、家园或角色当前位置等必要引用仍在时拒绝删除。
- 更新只写传入字段；`character/save` 的 `visual` 按字段合并，传入数组/字典整体替换，`channel_bindings: []` 清空所有绑定，缺省 `is_primary=false`。`current_location_id` 必须有效，三个状态分值均为 `0..100`。
- 导出与首发 11 份 JSON 同构聚合，`regions[].locations` 与顶层 `locations` 是同一批节点，导入按 ID 只写一次。数组按实体 ID 升序，关系按 `(source_id, target_id)` 升序。角色全回 `channel_bindings: []`；不导出存档、日志或实际密钥。`asset://...` 只保留引用，不打包素材文件。

## 5. DoD 验收清单

- [ ] 首发 **11 份** JSON 全部强校验，经真实加载入口离线导入；逐条读回初始关系。注入导入失败，证明不会留下半包或半组关系；使关系演化再重导，证明同键边和值保留且不重复，人工锁定字段未覆盖。缺默认玩家地点和角色默认地点各测一例，验证回退与中文警告。
- [ ] 单条/批量地点保存、同批邻接及失败整批回滚通过；删除清理邻接计数正确，有必要引用时拒删。分别验证同角色数组重复（含停用项）和跨角色启用冲突均返回 `409 SESSION_BINDING_CONFLICT`、原绑定不变；跨角色停用不占位，重新启用重查；覆盖 `is_primary`、多启用主绑定拒绝和调序后掩码不串号。
- [ ] 六条 `RouteSpec` 逐条核对请求、成功 `data` 和专用错误；关系方向、手工赋值投影和提交后单点广播正确；导出含 `relations`、排序与嵌套/扁平视图一致、绑定为空且无凭据或日志泄露。联验 [M3 汇总 DoD](../README.md) 的编译审批锁，不调用编译器私有实现。
- [ ] 测试部分 `setup()` 失败与重复 `teardown()`，确认无本卡带的注册、订阅或自有资源残留。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.1 世界内容包热加载与编辑路由`，使用 M3 Milestone/Labels 并标注 M1、M2 前置。PR 仅含卡带实现与经批准的验证文件，列出路由覆盖和绑定冲突实证；先合 M1、M2，再合本任务，之后联验 [首发数据包](../03-starter-packs-data/README.md)和[内容编译器](../02-content-compiler/README.md)。不含内部审阅文本，附建议合并顺序；云端推送需先经用户审阅确认。
