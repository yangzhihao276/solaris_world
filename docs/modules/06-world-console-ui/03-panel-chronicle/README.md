# M6.3 · 世界编年史与主动联系记录

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行启动 M6；若只依 `03`/`04` 契约提前做 Mock，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 分派与联调 | [M6.1 外壳](../01-theme-and-shell/README.md)交付公共接口后，与其余四个面板并行；按契约联调 [导演路由](../../04-world-director/02-lifecycle-and-routes/README.md)、[主动联系](../../05-interaction-and-media/02-proactive-messenger/README.md)和 [生图](../../05-interaction-and-media/03-visual-nai/README.md) |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)的暗线、事件及主动日志、[API 契约](../../../arch/03_API_CONTRACT.md)的编年史/配额接口、[UI 规范](../../../arch/04_UI_SPEC.md)与 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

设计和编码前必看 [界面参考.webp](../../../images/界面参考.webp)，重点观察玻璃层次与衬线编号。联调主题切换时可对照首发的 [今州](../../../images/今州.webp)、[黑海岸](../../../images/黑海岸.webp) 与仅作扩展参考的 [黎那汐塔](../../../images/黎那汐塔.webp)、[拉海洛](../../../images/拉海洛地图.webp)；面板本身不加载大区底图。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../views/world_console/js/panels/chronicle.js` | `views/world_console/js/panels/chronicle.js` | 本任务实现 |
| `../../../../views/world_console/js/api.js`、`../../../../views/world_console/js/store.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js` | 外壳公共接口 |

## 3. 实施提示词

```text
设计和编码前先看第 2 节的界面参考.webp。暗线卡、时间轴和微型剧场用低不透明度玻璃、1px 细双描边、淡金选中高亮以及大号衬线编号/日期建立层次；长剧情和副页签文字优先保证可读。只写 chronicle.js，以 mount/unmount 接入外壳。交付暗线折叠栏、带筛选分页的编年史、微型剧场回放和主动/生图记录副页签。以详细中文注释解释调试 Trace 门禁、现实日期与游戏时间差异、异步回收；用 Mock 查 remote/纯净/调试/跳过/降级状态及三视口双主题，提交可复现的验收记录，不新增测试文件。
```

## 4. 详细功能规格与防踩坑红线

1. **暗线概览**：顶部折叠卡片用 `bootstrap.active_arcs` 显示活跃暗线标题、进度、牵涉角色、当前节点与下一伏笔，空列表优雅留态。
2. **时间轴与回放**：`GET console/mod/director/events` 按 `page`、`page_size`、`region_id`、`character_id`、`category`、`milestone_only` 分页/筛选（默认 `page=1, page_size=20, milestone_only=false`），使用 `{items, total, page, page_size}`。事件按世界时间展示，可手风琴式展开 4～6 轮 `dialogues`（`speaker_id`、`speaker_name`、`action`、`dialogue`；不读存储字段 `mini_scene`）。`scene_mode === "remote"` 显示「✦ 终端远程连线」，不把 `planned_moves` 渲染成已移动事实。底层 `trace` **仅在调试态**出现，默认折叠；关闭调试时清除当前 Trace 视图，不把后端权限交给纯前端隐藏。
3. **副页签「主动联系与生图记录」**：两条日志 `GET console/mod/proactive/logs`、`GET console/mod/visual_nai/logs` 发送 `{character_id?, status?, wall_date?, page?, page_size?}`（默认第 1 页、20 条），响应只读 `{items, total}`，页码由本地请求状态维护。主动日志以 `kind` 区分 `text/image`，用 `status`（`sent/skipped/dry_run/failed`）、`reason`、`summary`、`sent_at_iso` 展示结果；未送达的时间是尝试或决策时间，不显示成已送达。生图日志只含 `kind="image"`，另读 `scene_hint_preview`、`fallback_reason`。非法筛选或分页按 `400 INVALID_REQUEST` 提示。
   - `GET console/mod/proactive/quota` 无 Query，读 `quiet_hours_active`、`text_used/text_limit`、`image_used/image_limit` 及 `characters[]` 的 `character_id`、`consecutive_unreplied`、`unreplied_limit`、`cooldown_remaining_minutes`、`next_allowed_at_iso`；展示全局已用/剩余与角色节奏，`null` 提示需等回复，非空是预估最早时间。使用 `+08:00` 现实自然日，不按游戏时间计，不把演练算作已发。
4. **渲染与生命周期**：所有标题、摘要、台词、暗线、日志与堆栈一律 `textContent` 或 `escapeHtml()`，不直接拼 HTML；用 `mount`/`unmount` 管理订阅、侦听和未完成加载，面板切换不残留状态更新或定时器。
5. **视觉与可读性**：暗线进度卡片、时间轴和微型剧场回放使用低不透明度玻璃、1px 细双描边和淡金选中高亮；Tick 编号与日期用衬线，Tick 和配额用等宽数字，台词和说明用清晰的中文无衬线。遇到长剧情、副页签正文或日志，按主题提高承载面的底色不透明度，不让装饰压低对比度。

## 5. DoD 清单

- [ ] Mock 验证活跃暗线折叠、事件四键分页与日志两键分页、`dialogues` 回放、远程徽标、调试 Trace 切换、日志图文状态及降级字段、配额键名及 `next_allowed_at_iso=null`；不可信文本以纯文本呈现。
- [ ] 浏览器实测 1440 / 1024 / 390 px × 浅深双主题，对照参考图检查时间层次、选中态与玻璃描边，确认长日志、伏笔、剧情回放和副页签正文清晰且不撑破布局。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M6`；Labels `module:m6`、`submodule:chronicle`。外壳先合；独立 PR 附 Mock/真实 API 对照与六格视口主题证据；未经用户审阅确认不推送。
