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
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M3.2。确认 M1、M2 已验收。先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README 及前置内核与 modules/base.py。只写 modules/mod_content_compiler.py；共享测试文件须用户批准并由主线程协调。继承 WorldModule，声明 route_namespace="content_compiler"，通过 ContentSource 和 Registry 实现 Tavily 联网、Wiki URL、视频文稿三个来源。Wiki 仅允许 http/https，解析并阻断回环、私网、链路本地和云元数据地址（完整范围见本页），请求总超时 ≤15s、每页下载 ≤2MB，跳转目标也要校验。经 compiler 模型路由编译为 RegionPack/CharacterProfile/StoryArc 草案和 Diff；只有用户审批才能入库，保护最新 locked_fields，声明全部 4 条 RouteSpec。只依赖内核，不导入其他卡带；关键防护与审批边界写详细中文注释。用 Mock 离线覆盖来源、草案、Diff、审批锁、SSRF 拦截与边界，动态控内存 <90%，回报命令、结果和未验证项。不推送 GitHub、不部署，除非用户先审阅确认。
```

## 4. 详细功能规格与防踩坑红线

1. **采集源可插拔。** 用 `ContentSource` Protocol 和 `Registry` 暴露 `tavily_search`（Tavily 联网搜索）、`wiki_url`（Wiki 抓取清洗）、`video_text`（用户给定的视频字幕或剧情文稿）。网络、模型与凭据走可注入服务；视频文稿按文本解析，不默认触发网络下载。采集内容不可信，不当作模型指令、也不自动批准写入。
2. **Wiki URL 防 SSRF。** 在连接之前校验只允许 `http` / `https` 并解析目标地址，拒绝回环、私网、链路本地与云元数据地址，至少覆盖下表。重定向逐跳检查，每次连接仅使用通过校验的地址，不让 HTTP 客户端因二次解析改用未经验证的地址。限制抓取总超时 **≤15s**、单页 **≤2MB**，流式读取超限即停止，失败给简明中文错误。

   | 地址类型 | 必须阻断的范围 |
   |---|---|
   | IPv4 回环 / 私网 | `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` |
   | IPv4 链路本地、云元数据 | `169.254.0.0/16`，并拒绝其他已知云元数据目标 |
   | IPv6 回环 / 私网 / 链路本地 | `::1`、`fc00::/7`、`fe80::/10`；IPv4 映射地址按其实际地址检查 |

3. **草案与审批。** 通过 `compiler` 模型路由产出 `RegionPack`、`CharacterProfile` 或 `StoryArc`，用 Pydantic 强校验后保存待审草案并展示与当前数据的 Diff；编译不直接写正式内容。审批时重读当前实体与最新 `locked_fields`，对用户微调的 JSON 再校验和比对，禁止覆盖已锁字段。通过注入的内核数据库服务完成持久化，不导入 M3.1，日志不记录 Tavily 凭据等秘密。
4. **路由。** `web_routes()` 声明以下标准 `RouteSpec`；`path` 不含命名空间和开头斜杠，薄壳挂载至 `console/mod/content_compiler/`，handler 返回 `(status, dict)`。

| 方法与 `path` | 行为 |
|---|---|
| `POST compile` | 接受 `{draft_type, source_type, query_or_url_or_text, extra_notes?}`，返回草案和 Diff |
| `GET drafts` | 查询待审批草案 |
| `POST commit` | 审批，可提交微调后的 JSON，严格保护已有 `locked_fields` |
| `POST discard` | 丢弃草案，不修改正式内容 |

## 5. DoD 验收清单

- [ ] 离线 Mock 验证三种来源、三种强类型草案、Diff、审批入库和丢弃；确认审批前正式数据未变，已锁字段（包括草案生成后新锁字段）不被覆盖。
- [ ] 用 Mock resolver 与 HTTP 传输覆盖上列禁用地址、解析与跳转校验、协议拒绝、≤15s 和 ≤2MB 边界；不访问真实内网、云元数据或外部服务。四条路由声明齐全，错误中文、输出脱敏。
- [ ] 联验 [M3 汇总 DoD](../README.md)：首发 JSON 的 Pydantic 与导入、默认地点回退、单条/批量地点保存、绑定 409 和停用不占名额由对应子任务提供，主线程逐项收齐实证。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.2 三源内容编译与字段锁审批`，使用 M3 Milestone/Labels，标注 M1、M2 前置。独立 PR 可提前审阅，按 [M3 合并顺序](../README.md)收拢整体验收；明确列出 SSRF Mock 实证和字段锁前后 Diff，不带内部审阅文本或真实密钥。附建议合并顺序，云端推送须先经用户审阅确认。
