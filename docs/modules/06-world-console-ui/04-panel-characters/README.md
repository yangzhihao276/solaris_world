# M6.4 · 角色档案、待办与私密日记

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行启动 M6；若只依 `03`/`04` 契约提前做 Mock，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 分派与联调 | 待 [M6.1 外壳](../01-theme-and-shell/README.md)交付公共接口后，与其余四个面板并行；按契约联调 [世界内容包](../../03-world-content/01-world-packs-module/README.md)、[导演路由](../../04-world-director/02-lifecycle-and-routes/README.md)、[对话桥接](../../05-interaction-and-media/01-chat-bridge/README.md) |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)的角色/关系/待办/私密日记、[API 契约](../../../arch/03_API_CONTRACT.md)、[UI 规范](../../../arch/04_UI_SPEC.md)及 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

设计和编码前必看 [界面参考.webp](../../../images/界面参考.webp)，重点观察编队槽位的卡片层次与留白。联调卡片、光环在不同大区色下的辨识度时，可对照首发的 [今州](../../../images/今州.webp)、[黑海岸](../../../images/黑海岸.webp) 与仅作扩展参考的 [黎那汐塔](../../../images/黎那汐塔.webp)、[拉海洛](../../../images/拉海洛地图.webp)；面板本身不加载大区底图。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../views/world_console/js/panels/characters.js` | `views/world_console/js/panels/characters.js` | 本任务实现 |
| `../../../../views/world_console/js/api.js`、`../../../../views/world_console/js/store.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js` | 外壳公共接口 |

## 3. 实施提示词

```text
设计和编码前先看第 2 节的界面参考.webp。把编队槽位的低不透明度玻璃、细双描边、轻高光、淡金选中态及留白秩序用于角色列表卡、状态进度条与侧边/私密日记抽屉，与 subtle_reactive 银绯光环微光协调；不照搬截图角色、账号或 UID。只写 characters.js，通过 api/store/toast 接外壳。实现头像、档案及衣橱、活跃层级、关系网、约定待办和私密日记。光环只按 visual.halo_mode 与角色状态渲染；待办查询用 GET todos，写入用 POST todo/save，以 03_API_CONTRACT.md 为准。写详细中文注释解释数据驱动、关系方向与角色隔离；Mock 验收附三视口双主题实证，不新增测试文件。
```

## 4. 详细功能规格与防踩坑红线

1. **头像与光环**：拖拽上传经 `POST console/assets/upload`，将返回 `"asset://..."` 保存为 `visual.avatar_url`，统一 `resolveAssetUrl()` 缓存加载与占位，换图或卸载时释放旧 Blob URL 引用。`visual.halo_mode === "subtle_reactive"` 时，仅在 `resonance_stability < 70` 或情绪剧烈波动触发纤细半透明银绯色光环微光，平静隐藏；动效用 `opacity`/`transform`，尊重减少动效，禁止按角色 ID 写分支。
2. **状态与档案**：显示心情、精力、共鸣稳定度三条进度条，当前穿搭/衣橱、跨世界认知词墙；通过 `POST console/mod/world_packs/character/save` 保存可私聊主角色、常驻、偶遇、暂离休眠（保留回忆与日记，不参与推演）等层级、衣橱/头像、`short_term_goal`（当前短期目标）与 `aftermath_hook`（上轮余波）；响应 `{character}` 用于更新档案。绑定区支持 `is_primary`，每角色最多一个启用主绑定（多个返回 `400 INVALID_CHANNEL_BINDING`）。保存同一角色的重复非空 `(channel_type, bound_session_umo)`（含停用项）或跨角色启用绑定冲突时，显示 `409 SESSION_BINDING_CONFLICT` 的中文 `message` 并保留表单；停用不占跨角色名额。
3. **关系**：从 `bootstrap.relations` 渲染有向边，首发初始关系可直接可视化（含角色对玩家、NPC 单向与双向互评；双向为两条边，不硬编码角色 ID）；显示阶段徽章、`affection`/`trust` 双条和 `latest_impression`。手动微调走 `POST console/mod/world_packs/relation/save`，写入用 `affinity`、`impression`，以响应 `{relation}` 更新；玩家边 `source_id=<character_id>, target_id="player"`，不反写，NPC 互评保留源和目标方向。
4. **约定待办**：列出当前角色及其状态，**以 [03_API_CONTRACT.md](../../../arch/03_API_CONTRACT.md) 为准**。`GET console/mod/chat_bridge/todos` 送 `{character_id?, status?}`，读取 `{items, total}`；新增、修改、完成、取消统一用 `POST console/mod/chat_bridge/todo/save`，写入前确认操作并锁定提交按钮。发送 `action`：`create` 送 `character_id` 和非空 `content`、不送 `id`；`update` 送 `id` 与实际更改字段；`complete/cancel` 除 `action` 外只送 `id`。`due_time_iso=null` 清期限，`due_hint` 只用于展示；读响应 `{todo}` 并同步筛选列表与共享待办状态。遇 `400 INVALID_TODO`、`404 TODO_NOT_FOUND` 或 `404 CHARACTER_NOT_FOUND` 保留输入并显示中文提示。
5. **私密日记**：信纸质感「偷看私密日记」抽屉，通过 `GET console/mod/director/diaries` 以 `{character_id, page?, page_size?}` 分页，读取 `{items, total, page, page_size}`；切换角色或关闭面板不能混入上次请求结果。日记、认知词、待办及其他文本只走 `textContent`/`escapeHtml()`；支持键盘和窄屏阅读，卸载时释放监听。
6. **视觉与状态层级**：角色列表卡、状态进度条、侧边详情与私密日记抽屉沿用低不透明度玻璃、1px 细双描边、轻高光、淡金选中反馈和克制留白；日记保留信纸质感与长文对比度。选中高亮不盖过 `visual.halo_mode === "subtle_reactive"` 驱动的纤细银绯微光，装饰不替代文本状态，不复刻截图角色、账号或 UID。

## 5. DoD 清单

- [ ] Mock 验证头像本地引用、两角色不同光环设置、三状态条、衣橱、暂离休眠及认知词墙；验证目标/余波可展示及保存，启用主绑定互斥，同角色含停用重复绑定及跨角色冲突均中文提示并保留输入。首发初始有向边及关系微调方向正确；待办四类写操作确认后只走 `todo/save`，同步返回 `todo`；切换角色不串日记。
- [ ] 浏览器实测 1440 / 1024 / 390 px × 浅深双主题、长内容/抽屉与空数据；检查角色卡和进度条可辨、选中态不掩盖银绯光环、日记文字清晰。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M6`；Labels `module:m6`、`submodule:characters`。外壳先合，PR 附实际待办路由、六格视口主题及隔离实证；未经用户审阅确认不推送。
