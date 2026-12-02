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
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M3.1。确认 M1、M2 已验收；先读 AGENTS.md、docs/arch/01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md（后四份均在 docs/arch/）、本任务 README，以及前置内核和 modules/base.py。仅写 modules/mod_world_packs.py；首发数据和微内核只读，共享测试文件须经用户批准且由主线程协调。继承 WorldModule，声明 route_namespace="world_packs"，实现 JSON 热加载/强校验/字段锁/导出，缺默认玩家或角色地点回退首个可用安全屋/枢纽并记录中文警告。声明接口契约中的全部 6 条 RouteSpec；location/save 支持单条与 locations[] 批量；绑定校验走微内核事务，启用冲突返回 409 SESSION_BINDING_CONFLICT 并保留原绑定，停用不占名额；关系微调遵守角色→player 或角色互评。关键处写详细中文注释，日志、响应及导出脱敏，禁止同层导入和按角色 ID 分支。用离线合成数据与首发包逐项验证，动态控内存 <90%；无入库授权时只用离线命令或临时脚本，回传实证。未经用户审阅确认不推送 GitHub、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **导入与热加载。** 用内核 Pydantic 模型校验已约定目录下的 JSON（包括根级玩家档案和子目录中的大区、角色、暗线）；检查 ID、地点、连边和角色引用。写入时保护已有 `locked_fields`，不能用新包静默覆盖人工锁定数据；校验失败给出中文定位信息。
2. **默认地点兜底。** 若当前包不含 `WorldState.player_location_id`，或缺角色的默认地点（首发为 `jinzhou_safehouse`），按稳定加载顺序选择首个可用 `safehouse` 或 `hub` 并记录中文警告，包含原地点与回退地点。没有可用安全屋/枢纽时报告校验失败，不保存悬空位置；不覆盖仍有效的当前位置。
3. **绑定与关系。** 保存或启用 `channel_bindings` 时由微内核在事务内校验：相同 `channel_type` 与非空 `bound_session_umo` 不得由两个角色同时启用；`enabled=False` 不占名额。冲突返回 `(409, {"code": "SESSION_BINDING_CONFLICT", "message": "中文提示"})`，保留原绑定；原样回传 `***已配置***` 时保留原密钥。对玩家只保存 `角色 → PLAYER_ID`；NPC 互评按 `角色 A → 角色 B`，不反写、不直接更新关系表或自行广播。
4. **路由。** `web_routes()` 返回以下 `RouteSpec`；相对 `path` 不含开头斜杠或命名空间，薄壳拼接 `console/mod/world_packs/`。handler 用 `async (params, body) -> (status, dict)`，不引入 AstrBot HTTP 对象。关键操作走结构化中文日志。

| 方法与 `path` | 行为 |
|---|---|
| `POST region/save` | 新增/编辑大区，锁定人工修改字段；支持 `asset://...` 本地底图 |
| `POST location/save` | 编辑节点坐标和连线；既支持单节点，也支持 `{locations: [{id, x, y, ...}, ...]}`，供一键排版一次提交 |
| `POST location/delete` | 删除节点并清理相连边 |
| `POST character/save` | 编辑角色、活跃层级、衣橱和通道绑定，按事务规则校验 |
| `POST relation/save` | 手动微调阶段、好感、信任和标签，遵守关系边方向与内核写入契约 |
| `GET export` | 导出全部世界内容包的 JSON 备份，不泄露通道密钥或其他凭据 |

## 5. DoD 验收清单

- [ ] 首发 JSON 全量通过 Pydantic 与加载器导入；缺默认玩家地点和角色默认地点各测一例，证明回退位置正确且有中文警告；校验热加载不覆盖人工锁定字段。
- [ ] 单条及 `locations[]` 批量保存都读回正确坐标；验证节点删除清理连边，绑定冲突真实返回 409 并保留原数据、停用不占名额、重启用仍校验；覆盖玩家关系方向和 NPC 互评。
- [ ] 六条路由声明齐全，中文日志、响应和导出无凭据泄露；联验 [M3 汇总 DoD](../README.md) 的 Mock 编译草案/Diff、审批锁与 Wiki 防 SSRF，不调用编译器私有实现。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.1 世界内容包热加载与编辑路由`，使用 M3 Milestone/Labels 并标注 M1、M2 前置。PR 仅含卡带实现与经批准的验证文件，列出路由覆盖和绑定冲突实证；先合 M1、M2，再合本任务，之后联验 [首发数据包](../03-starter-packs-data/README.md)和[内容编译器](../02-content-compiler/README.md)。不含内部审阅文本，附建议合并顺序；云端推送需先经用户审阅确认。
