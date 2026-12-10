# M5.3 · NAI 视觉与配图

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[脱敏日志](../../01-kernel-core/03-logger/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)、[无状态通道](../../02-kernel-runtime/03-channel-adapters/README.md) |
| 并行与交接 | 与 [M5.1 对话](../01-chat-bridge/README.md)、[M5.2 主动联系](../02-proactive-messenger/README.md)并行；[M7.2 宿主钩子](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md)注入 NAI 和上下文回调 |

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

1. **媒体插槽与生命周期**：`setup()` 注册 `nai_image`（`MediaProvider`），订阅 `world.media.requested`。按 `media_type` 接收图片请求；必填 `character_id`、`event_id`、`media_type`、`scene_hint`、`dry_run`、`trace_id`，可选 `channel_type`（默认 `vocechat_dm`）、`caption_hint`、`target_binding_index`、`target_binding_ref`。异步 `teardown()` 幂等撤销订阅与注册、释放自身资源；不关闭借用的宿主 NAI 插件，允许部分启动后调用。
2. **配额与演练**：按 `+08:00` 现实自然日检查全局 `max_images_per_day`，仅真实送达扣配额；正式决定记 `proactive_logs(kind="image")` 与脱敏结构化日志，区分 `sent/skipped/failed`。纯只读演练只预览，不发图、不回写、不写任何持久日志；历史 `dry_run` 记录仍可查。
3. **只读标签库与场景词**：按插件相对布局跨平台推导 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`（Danbooru 标签助手 322 条库），支持配置 `danbooru_cache_path` 覆盖，禁止写回或硬编码主机绝对路径。按 `visual.danbooru_tag` 或 `visual.danbooru_name_hint` 匹配，结合 `visual.current_outfit`、`visual.signature_traits`、`visual.halo_mode`、事件信标的场景资料及天气生成 NAI 5 场景词，不按角色 ID 分支、不擅自换装。
4. **`_generate_one` 薄适配与降级**：由薄壳经 `context.get_all_stars()` 找到已启用的 `astrbot_plugin_nai_image`，注入生成回调，复用其授权、画风、故障转移和归档。用 `inspect.signature` 检查 `_generate_one`，仅传签名支持的关键字参数；候选为 `prompt`、`style`、`size` 和 `apply_outfit=False`。无法探测、无法以支持的参数表达请求或有未满足的必填参数时，视为签名不兼容；调用遇 `TypeError`、运行时异常、插件缺失、`(None, reason)` 或发送失败，记录明确中文脱敏降级理由并保留已发文字，不重复推送。
5. **锁定目标与成对回写**：文字触发的配图必须同时取得 `target_binding_index` 和 `target_binding_ref={channel_type, bot_uid, target_id, bound_session_umo}`。发图前重新核对索引、启用状态、图片发送能力和完整目标，仍匹配才用当前密钥经同一 Registry 通道 `send_image`（VoceChat 三步协议由通道实现）；失效即跳过并记原因，不转发到其他会话。只有独立媒体请求允许两项均为空并自行选择一次绑定。仅图片实际送达后（非生成或上传成功）通过注入回调用锁定绑定的 `bound_session_umo` 获取会话、缺失先创建，调用 `add_message_pair` 写 `user` 锚点 `[系统情境：{character_name}发来一张现场照片：{scene_brief}]` 和一条 `assistant` 图片说明；无文案时用 `scene_brief` 组成完整一句，不写二进制或伪造锚点。
6. **日志 RouteSpec**：`route_namespace="visual_nai"`。`GET console/mod/visual_nai/logs` 接 `DeliveryLogQuery={character_id?, status?, wall_date?, page?, page_size?}`，默认第 1 页每页 20 条（`page_size` 范围 `1..100`），其余筛选缺省不限制；返回 `{items: VisualNaiLog[], total: int}`，按 `sent_at_iso`、`id` 降序。`VisualNaiLog = Omit<ProactiveLog, "kind"> & {kind: "image", scene_hint_preview: string, fallback_reason: string}`：仅图记录，场景提示词摘要脱敏且缺省为空串，未降级时理由为空串；关联元数据单独投影，不改共用日志基础列，不返回完整 Prompt、凭据或二进制。非法状态、日期或分页返回 `400 INVALID_REQUEST`。

## 5. DoD 清单

- [ ] 离线 Mock 验证已送达文字触发配图、同一绑定发送、仅实际发图后成对回写；模拟绑定停用、目标或索引变更时跳过、不改投；生成/上传成功但发送失败及演练均无回写。
- [ ] 验证现实日配额、默认相对路径与覆盖路径只读、场景词随穿搭/光环/天气而变。Mock 当前签名、可兼容的参数删改、不兼容签名以及 `TypeError` 和运行时异常，确认只传支持参数（支持 `apply_outfit` 时传 `false`），失败记明确降级日志并保留纯文字。
- [ ] 独立加载无卡带互相 `import`，生图日志精确键名、分页/过滤/错误及脱敏正确；反复或部分启动后卸载无残余订阅、注册或自有资源，借用宿主插件不被关闭。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:visual-nai`。独立 PR 列明生成回调、只读验证和媒体降级实证；建议在 M5.2 之后合并并联合验收。未经用户审阅确认不推送。
