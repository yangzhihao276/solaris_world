# M6.5 · 内容编译与 Diff 审批

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行启动 M6；若只依 `03`/`04` 契约提前做 Mock，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 分派与联调 | 待 [M6.1 外壳](../01-theme-and-shell/README.md)交付公共接口后，与其余四个面板并行；按契约联调 [M3 内容编译器](../../03-world-content/02-content-compiler/README.md) |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)的采集源插槽、[数据契约](../../../arch/02_DATA_CONTRACT.md)的 `locked_fields`、[API 契约](../../../arch/03_API_CONTRACT.md)的编译与草案接口、[UI 规范](../../../arch/04_UI_SPEC.md)与 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

设计和编码前必看 [界面参考.webp](../../../images/界面参考.webp)，以其控件边框、星芒和主按钮为参考。联调表单与 Diff 在不同大区色下的对比度时，可对照首发的 [今州](../../../images/今州.webp)、[黑海岸](../../../images/黑海岸.webp) 与仅作扩展参考的 [黎那汐塔](../../../images/黎那汐塔.webp)、[拉海洛](../../../images/拉海洛地图.webp)；面板本身不加载大区底图。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../views/world_console/js/panels/compiler.js` | `views/world_console/js/panels/compiler.js` | 本任务实现 |
| `../../../../views/world_console/js/api.js`、`../../../../views/world_console/js/store.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js` | 外壳公共接口 |

## 3. 实施提示词

```text
设计和编码前先看第 2 节的界面参考.webp。沿用盘古终端细描边、星芒点缀与主操作按钮体系；主动提高左右分栏表单、Diff 与 locked_fields 标记区的卡片底色不透明度，以满足浅深主题的 WCAG 对比度。只实现 compiler.js。提供联网、Wiki 链接、视频文稿三选一，完成草案列表、可编辑表单与 Diff、locked_fields 标识、审批与丢弃。遵循 03 的接口与真实错误格式，采集一律交给后端，不直连外站。用详细中文注释说明字段锁、转义和异常恢复；离线 Mock 验证三种来源与三视口双主题，不新增测试文件。
```

## 4. 详细功能规格与防踩坑红线

1. **采集入口**：联网搜索、Wiki 链接、视频文稿三选一，按 `manifest.content_sources` 中已启用的 `source_type` 与 `input_kind` 渲染输入。`POST console/mod/content_compiler/compile` 发 `{draft_type, source_type, query_or_url_or_text, extra_notes?}`，前三项必填（`draft_type="region"|"character"|"story_arc"`、输入非空），收 `{draft, diff}`；草案只进入 `pending` 不改正式内容。前端不抓取 URL、不绕过后端、不暴露凭据。`GET console/mod/content_compiler/drafts` 送 `{status?, page?, page_size?}`、收 `{items, total, page, page_size}`；默认第 1 页、每页 20 条；审批页可显式筛 `status="pending"`，合法状态含 `pending/committed/discarded`。草案字段用 `id`、`draft_type`、`source_type`、`status`、`target_id`、`payload`、`source_summary`、`warnings`、`created_at_iso`、`updated_at_iso`。
2. **表单与 Diff**：桌面左右分栏（可编辑预览表单、字段差异），窄屏按顺序堆叠。按 `diff[]` 的 `path`（JSON Pointer）、`op`（`add/replace/remove`）、`before`、`after`、`locked` 展示差异，用 `op` 区分新增/删除时的 `null` 与真实值。`locked=true` 只显示建议，不提供覆盖操作；后端最终强制保护。角色草案及补丁不含 `channel_bindings` 或 `active_tier`，不生成编辑控件并提示「编译器不能修改通道绑定或活跃层级，请到角色档案调整」。
3. **审批**：`POST console/mod/content_compiler/commit` 送 `{draft_id, patched_payload?}`（省略用原草案；可写补丁按类型与顶层键合并，传 `id` 必须等于原 `target_id`），读取 `{draft_id, committed_type, target_id}`。`POST console/mod/content_compiler/discard` 只送 `{draft_id}`、收 `{discarded_id}`，重复丢弃幂等。仅接口成功后同步草案与角标，提交锁定防连点。失败保留输入并用中文 Toast：用契约归一化区分 400（`INVALID_COMPILER_INPUT`、`SOURCE_URL_REJECTED`、`SOURCE_FETCH_FAILED`、`COMPILATION_FAILED`、`INVALID_REQUEST`、`INVALID_DRAFT_PAYLOAD`、`COMPILER_FIELD_FORBIDDEN`）、`404 DRAFT_NOT_FOUND` 和 409（`DRAFT_NOT_PENDING`、`LOCKED_FIELD_CONFLICT`）；不把暂存视为已入库。
4. **安全与卸载**：Wiki、模型草案和对比文本使用 `textContent` 或 `escapeHtml()`，不能直接插入 HTML；面板卸载时释放请求与监听资源。
5. **高密度视觉**：沿用盘古终端细描边、星芒点缀与主操作按钮。左右分栏表单、Diff 和 `locked_fields` 标记所在卡片主动提高底色不透明度；浅深主题均按文字与实际合成背景检查 WCAG AA（正文对比度 ≥ 4.5:1），锁定状态有文字标识，不只靠颜色区分。

## 5. DoD 清单

- [ ] Mock 验证三种采集入口、草案分页与精确 DTO、表单编辑、JSON Pointer Diff、受锁字段提示与审批/丢弃；角色受保护字段无控件、不发包并有中文提示；失败保留输入，外部文本不被执行。
- [ ] 浏览器实测 1440 / 1024 / 390 px × 浅深双主题，检查长文、Diff 与操作区无横向溢出，实测表单和 Diff 的实际背景对比度，确认锁定字段不靠颜色单独标识。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M6`；Labels `module:m6`、`submodule:compiler`。外壳先合，独立 PR 附锁字段的差异与六格视口主题证据；未经用户审阅确认不推送。
