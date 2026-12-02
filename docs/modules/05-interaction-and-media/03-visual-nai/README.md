# M5.3 · NAI 视觉与配图

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[脱敏日志](../../01-kernel-core/03-logger/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)、[无状态通道](../../02-kernel-runtime/03-channel-adapters/README.md) |
| 并行与交接 | 与 [M5.1 对话](../01-chat-bridge/README.md)、[M5.2 主动联系](../02-proactive-messenger/README.md)并行；[M7 薄壳](../../07-assembly-and-deploy/01-plugin-shell-and-api/README.md)注入 NAI 和上下文回调 |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)第六节实查（通道、生图、会话）、[数据契约](../../../arch/02_DATA_CONTRACT.md)的视效/日志/载荷、[API 契约](../../../arch/03_API_CONTRACT.md)的生图日志、[UI 规范](../../../arch/04_UI_SPEC.md)的记录副页签，以及 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../modules/mod_visual_nai.py` | `modules/mod_visual_nai.py` | 本任务实现 |
| `../../../../modules/base.py`、`../../../../kernel/contracts.py`、`../../../../kernel/registry.py` | `modules/base.py`、`kernel/contracts.py`、`kernel/registry.py` | 插槽契约 |
| `../../../../kernel/database.py`、`../../../../kernel/channels/vocechat_dm.py` | `kernel/database.py`、`kernel/channels/vocechat_dm.py` | 记录与无状态发送 |
| `../../../../main.py`、`../../../../_conf_schema.json` | `main.py`、`_conf_schema.json` | M7 接入，不在本任务改动 |
| `../../../../tests/test_m5_bridges.py` | `tests/test_m5_bridges.py` | 联验参考，入库待确认 |

## 3. 实施提示词

```text
只实现 mod_visual_nai。通过 Registry 注册 nai_image，订阅契约事件；注入墙钟、缓存路径、生成及上下文回调，调用无状态通道。用离线假 NAI、假通道与临时只读缓存验证配额、演练、衣着、失败降级、发图锚点和日志查询。写详细中文注释，禁止直接导入兄弟卡带、写缓存或调用真实手机；返回可复现命令和结果，不默认新增测试文件。
```

## 4. 详细功能规格与防踩坑红线

1. **媒体插槽**：注册 `nai_image`（`MediaProvider`），订阅 `EventNames.WORLD_MEDIA_REQUESTED`（`world.media.requested`）。按 `media_type` 接收图片请求；事件带 `character_id`、`event_id`、`media_type`、`scene_hint`、`dry_run`、`trace_id`，可选 `channel_type`（默认 `vocechat_dm`）、`caption_hint`；不直接依赖主动卡带。
2. **配额与演练**：用 +08:00 现实自然日校验全局 `max_images_per_day`，不按游戏日计数。演练只预览、不真实推图、不写正式对话；每次执行记录 `proactive_logs(kind="image")` 与结构化日志，区分 `sent`、`skipped`、`dry_run`、`failed` 及理由，不泄露凭据。
3. **只读标签库与场景词**：按插件相对布局跨平台推导 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`（Danbooru 标签助手 322 条库），支持配置 `danbooru_cache_path` 覆盖；只读、不写回、无本机绝对路径。按 `danbooru_tag` 或名称提示匹配标签，结合 `current_outfit`、`signature_traits`、`visual.halo_mode`、地点及天气生成 NAI 5 场景词，禁止按具体角色 ID 分支，不擅自换装。
4. **出图、发送与上下文**：由薄壳用 `context.get_all_stars()` 找已启用的 `astrbot_plugin_nai_image`（NAI 生图插件），通过注入回调复用 `_generate_one(prompt=..., style=..., size=..., apply_outfit=False)`，继承现成凭据、画风、故障转移与归档。用 Registry 按类型取无状态 `ChannelAdapter`，显式传当前角色启用 binding 调 `send_image`；VoceChat 三步传图由通道模块负责。只在图片成功送达后通过上下文回调写入对应会话锚点（例如 `[发送了一张现场照片：…]`），不得用 `append_message` 当成玩家内容写入。缺插件、返回 `(None, reason)`、生成或发送异常时记录降级原因，保留已发文字，不重复发送或伪造锚点。
5. **日志接口**：声明 `route_namespace="visual_nai"`，`web_routes()` 返回 `RouteSpec`：`GET console/mod/visual_nai/logs` 按 `character_id`、`status`、`wall_date`、`page`、`page_size` 查询 `{items, total}`，含 `event_id`、提示词摘要、状态、降级原因与 `trace_id`，供 [编年史面板](../../06-world-console-ui/03-panel-chronicle/README.md)消费。

## 5. DoD 清单

- [ ] 验证真实发送链路的 Mock 顺序为先成功发文字、再消费图片请求、成功发图后回写锚点；演练不发不回写，发图失败无锚点。
- [ ] 验证现实日配额边界、默认相对路径和配置覆盖均只读，场景词随穿搭/光环/天气而变，调用使用 `apply_outfit=False`；NAI 不可用、失败等能优雅保留纯文字。
- [ ] 独立加载无卡带互相 `import`，生图日志分页/过滤及脱敏正确。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:visual-nai`。独立 PR 列明生成回调、只读验证和媒体降级实证；建议在 M5.2 之后合并并联合验收。未经用户审阅确认不推送。
