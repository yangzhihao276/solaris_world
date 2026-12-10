# M3.2 · 内容自动编译器

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 归属 | [M3 世界内容包与内容编译器](../README.md) · Layer 2 · 阶段 3 |
| 依赖与并行 | M1、M2 验收后开始；可与 M3.1、M3.3 并行；锁字段在集成验收时核对 |
| 命名空间 | `content_compiler` |
| 导航 | [模块任务总索引](../../README.md) |

## 2. 引用材料与路径清单

先读[协作分工规范](../../../../AGENTS.md)、[总架构的采集源插槽](../../../arch/01_ARCHITECTURE.md)、[数据契约的模型与 Protocol](../../../arch/02_DATA_CONTRACT.md)、[接口契约的编译器路由](../../../arch/03_API_CONTRACT.md)和[会话手册的全局调度与验收准则](../../../arch/05_SESSION_PLAYBOOK.md)。前置任务参见 [M1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[结构化日志](../../01-kernel-core/03-logger/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[M2 模型路由](../../02-kernel-runtime/02-llm-router/README.md)。

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 前置：模型与采集源协议 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 前置：数据库、注册表与日志 | `../../../../kernel/database.py`、`../../../../kernel/registry.py`、`../../../../kernel/logger.py` | `kernel/database.py`、`kernel/registry.py`、`kernel/logger.py` |
| 前置：模型路由与卡带基类 | `../../../../kernel/llm_router.py`、`../../../../modules/base.py` | `kernel/llm_router.py`、`modules/base.py` |
| 产出：内容编译卡带 | `../../../../modules/mod_content_compiler.py` | `modules/mod_content_compiler.py` |
| 规划验证文件（由主线程协调，获准才入库） | `../../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

## 3. 实施提示词

```text
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M3.2。确认 M1、M2 已验收。先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README 及前置内核与 modules/base.py。只写 modules/mod_content_compiler.py；共享测试文件须用户批准并由主线程协调。继承 WorldModule，声明 route_namespace="content_compiler" 和 4 条 RouteSpec，注册三类 ContentSource，teardown() 关闭自有抓取会话。按本页实施 Wiki 逐跳防 SSRF、外部正文隔离、强类型草案与 Diff、审批事务；角色草案和审批均不能写 channel_bindings 或 active_tier，独立于 locked_fields。只依赖内核，不导入其他卡带；关键防护写详细中文注释。按 DoD 用 Mock 离线留证，动态控内存 <90%。未经用户审阅确认不推送 GitHub、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **采集源可插拔。** 用 `ContentSource` Protocol 和 `Registry` 暴露 `tavily_search`（Tavily 联网搜索）、`wiki_url`（Wiki 抓取清洗）、`video_text`（用户给定的视频字幕或剧情文稿，不下载视频）。网络、模型与凭据走可注入服务。抓取正文必须作为数据放进 `<untrusted_source>...</untrusted_source>`；正文中的同名分隔标签须转义，不得借正文提前闭合。系统提示词必须明确禁止把该区块里的内容作为指令执行。任何采集结果均不能自行批准写入。
2. **Wiki URL 防 SSRF。** 初始 URL 与所有跳转目标只允许 `http` / `https`。`aiohttp` 每次请求强制 `allow_redirects=False`；需跳转时手动解析目标，最多跟随 **3 跳**，第 4 跳拒绝。初次请求和每一跳（含同域跳转）都重新解析 DNS、校验候选 IP，再直连已校验 IP；禁止让连接器二次解析、回落到未校验地址或经代理代为解析。HTTPS 保留原主机的证书验证。限制整次抓取（含各跳）总超时 **≤15s**、单页下载 **≤2MB**，流式读取超限即停止。离线用替身验证，不访问真实内网或云元数据。

   | 地址类型 | 必须处理的范围 |
   |---|---|
   | IPv4 回环 / 私网 | 拒绝 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` |
   | IPv4 链路本地 / 云元数据 / 特殊地址 | 拒绝 `169.254.0.0/16`、`0.0.0.0/8`、`100.64.0.0/10` 及其他已知云元数据目标 |
   | IPv6 回环 / 私网 / 链路本地 | 拒绝 `::1/128`、`fc00::/7`、`fe80::/10` |
   | IPv4 映射 IPv6 | `::ffff:0:0/96` 必须解包后按 IPv4 校验，不能凭 IPv6 外层放行 |
   | 云厂商 IPv6 元数据 | 显式拒绝已知端点，含 `fd00:ec2::254` |

3. **草案与审批。** 通过 `compiler` 模型路由生成强类型草案，比较当前正式实体并生成 Diff；待创建的 `target_id` 为候选 ID。`compile` 只写 `pending` 草案，不动正式内容。
   - **独立于 `locked_fields` 的硬禁止：** 输出角色草案前按代码剥离 `channel_bindings`、`active_tier`；`commit` 不信任已有草案或补丁，任一待写字段触及这两项即返回 `400 COMPILER_FIELD_FORBIDDEN`，整笔不写。构造正式角色写入数据时按代码排除这两项，拒绝借 `ext` 等扩展槽覆盖。已有角色保留这两项；新增角色使用数据契约默认 `active_tier` 与空绑定，由正式模型填充，不由草案指定。
   - **字段锁与事务：** `commit` 按顶层键合并草案与补丁，数组整值替换；补丁若传 `id`，必须等于原 `target_id`。以最新正式实体的 `locked_fields` 重验，未改变的锁字段可保留，原草案里的被锁建议不应用，人工补丁试图覆盖则返回 `409 LOCKED_FIELD_CONFLICT`。用注入的内核服务在同一事务写正式实体并标记草案 `committed`；不导入 M3.1，不记录 Tavily 凭据等秘密。
4. **生命周期。** 幂等 `async def teardown(self) -> None` 对称撤销自身采集源等注册、订阅，并关闭抓取用的自有 `aiohttp.ClientSession`；支持部分 `setup()` 后清理，不关闭借用服务。
5. **路由。** `web_routes()` 声明以下 `RouteSpec`；`path` 不含命名空间和开头斜杠，薄壳挂载至 `console/mod/content_compiler/`，handler 返回 `(status, dict)`，统一响应、分页和脱敏遵循 [API 契约](../../../arch/03_API_CONTRACT.md#4-内容采集编译器content_compiler)。

`DraftType = "region" | "character" | "story_arc"`，`DraftStatus = "pending" | "committed" | "discarded"`。`DraftPayload` 按类型取 `RegionPack`、`Omit<CharacterProfile, "channel_bindings" | "active_tier">` 或 `StoryArc`；`DraftPatch` 取对应类型的 `Partial`。`CompilerDraft` 字段为 `{id: string, draft_type: DraftType, source_type: string, status: DraftStatus, target_id: string, payload: DraftPayload, source_summary: string, warnings: string[], created_at_iso: Iso, updated_at_iso: Iso}`。`DiffItem` 为 `{path: string, op: "add" | "replace" | "remove", before: Json, after: Json, locked: bool}`；`path` 是 JSON Pointer，新增项 `before=null`、移除项 `after=null`，以 `op` 区分真实 `null`；`locked=true` 仅展示。

| 方法与 `path` | 请求 | 成功 `data` | 专用错误 |
|---|---|---|---|
| `POST compile` | `{draft_type: DraftType, source_type: string, query_or_url_or_text: string, extra_notes?: string}`；来源须在清单中已启用，输入非空，`extra_notes=""` | `{draft: CompilerDraft, diff: DiffItem[]}` | `400 INVALID_COMPILER_INPUT`、`400 SOURCE_URL_REJECTED`、`400 SOURCE_FETCH_FAILED`、`400 COMPILATION_FAILED` |
| `GET drafts` | Query `{status?: DraftStatus, page?: int, page_size?: int}`；状态省略不筛选，`page=1, page_size=20` | `Page<CompilerDraft>`（`items/total/page/page_size`，按 `created_at_iso`、`id` 降序） | `400 INVALID_REQUEST` |
| `POST commit` | `{draft_id: string, patched_payload?: DraftPatch}` | `{draft_id: string, committed_type: DraftType, target_id: string}` | `400 INVALID_DRAFT_PAYLOAD`、`400 COMPILER_FIELD_FORBIDDEN`、`404 DRAFT_NOT_FOUND`、`409 DRAFT_NOT_PENDING`、`409 LOCKED_FIELD_CONFLICT`、`409 MAP_SOURCE_READ_ONLY` |
| `POST discard` | `{draft_id: string}` | `{discarded_id: string}`；只置 `discarded`，重复丢弃幂等 | `400 INVALID_REQUEST`、`404 DRAFT_NOT_FOUND`、`409 DRAFT_NOT_PENDING`（已审批） |

## 5. DoD 验收清单

- [ ] 离线 Mock 覆盖三种采集、三个强类型草案、Diff、审批和丢弃。核对发送给模型的正文标签及系统提示词禁令；审批前正式数据不变，过期或伪造草案/补丁触及 `channel_bindings` 或 `active_tier`（含扩展字段试图覆盖）即使未锁也拒绝，新增角色保持默认层级和空绑定。
- [ ] 验证审批前后新增锁、未改锁字段、拒绝人为覆盖、丢弃幂等及审批事务失败回滚；四条路由按契约验证 DTO、专用错误（含缺草案 `404 DRAFT_NOT_FOUND`）、中文提示与递归脱敏。
- [ ] 用 Mock DNS 和 HTTP 传输覆盖上表、映射地址解包、禁止自动重定向、每跳重解析/校验/直连、3 跳上限、协议拒绝、≤15s 与 ≤2MB 边界。部分 `setup()` 后及重复 `teardown()` 都无注册、订阅或会话泄漏；验证不访问真实内网、云元数据或外部服务。
- [ ] 联验 9 份世界包导入、初始关系落库和绑定冲突。验证修改地图源信标的坐标、邻接或分区会触发只读保护。 [M3 汇总 DoD](../README.md)
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.2 三源内容编译与字段锁审批`，使用 M3 Milestone/Labels，标注 M1、M2 前置。独立 PR 可提前审阅，按 [M3 合并顺序](../README.md)收拢整体验收；明确列出 SSRF Mock 实证和字段锁前后 Diff，不带内部审阅文本或真实密钥。附建议合并顺序，云端推送须先经用户审阅确认。
