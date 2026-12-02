# M1.1 · 开放式模型与跨模块契约

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.1 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 0 数据模型、Layer 1 公共协议与 Layer 2 卡带基类 |
| 前置子模块 / 并行 | 无；可与 [M1.4 素材](../04-assets/README.md) 并行，先冻结公共字段和签名 |
| 建议 GitHub Issue / Labels / 分支 | `M1.1 定义开放模型、事件与卡带契约` / `module:m1`、`area:contracts` / `feat/m1-models-contracts` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)：主线程与实施边界；[总架构](../../../arch/01_ARCHITECTURE.md)第二～五节：分层、扩展插槽、角色数据驱动。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第一～三节及第五节：推荐值、模型、声明、12 个载荷、日志模型、路由与 Protocol。
- [API 契约](../../../arch/03_API_CONTRACT.md)第一～三节：命名空间、HTTP 包裹和 Manifest；[会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

前置依赖代码：无；卡带基类只依赖协议，不导入注册表实现。

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 工程/核心依赖 | `../../../../pyproject.toml` | `pyproject.toml` |
| 运行依赖 | `../../../../requirements.txt` | `requirements.txt` |
| 数据与声明模型 | `../../../../kernel/models.py` | `kernel/models.py` |
| 常量、载荷与协议 | `../../../../kernel/contracts.py` | `kernel/contracts.py` |
| 卡带基类 | `../../../../modules/base.py` | `modules/base.py` |
| 共享离线回归（仅用户确认且被指定为负责人时可写） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
实施 M1.1。读 AGENTS.md 与 docs/arch/01～03 对应章节及 05 的全局调度与验收准则，以 AGENTS.md 为先。只可写 pyproject.toml、requirements.txt、kernel/models.py、kernel/contracts.py、modules/base.py；除非用户批准并指定负责共享回归，不写测试文件。禁止改事件总线、数据库、下游卡带及宿主接线。
逐字段落实开放式 Pydantic v2 模型、PLAYER_ID、12 个强类型载荷、RouteSpec、三个 Protocol 与 WorldModule 声明。签名和字段按契约，不用空默认值掩盖必填项。给扩展点和命名空间边界写详细中文注释。离线验证模型与路由，向下游交付接口签名及实证。
```

## 4. 详细功能规格与防踩坑红线

- 声明 `pydantic>=2.0`、`aiohttp`；测试依赖声明 `pytest`、`pytest-asyncio`、`pytest-xdist`，新环境可复现。开放实体继承 `ExtensibleModel`，`ConfigDict(extra="allow")`，显式 `ext: dict[str, Any] = Field(default_factory=dict)`；核心字段强校验，卡带扩展写命名空间 `ext`，不得擅改核心字段。
- `WorldState`：模式 `realtime`（1x）/`accelerated`/`paused`，`speed_multiplier` 默认 `1.0` 且 `ge=1.0, le=48.0`；现实心跳默认 90 分钟（5～1440）、闲置反哺默认 10 分钟（1～120）、冷却默认 120 分钟（5～1440）、勿扰默认 01:00～08:30、每日主动默认 4（0～30）/发图默认 2（0～15）、连续未回复默认 2（1～5）；世界 ISO 时间 +08:00。`debug_mode`/`dry_run_mode` 默认关、`log_level` 默认 `INFO`，调试关闭时不启用演练；`model_routes` 为开放字典（`director`/`actor`/`compiler` 默认空，跟随 AstrBot），支持 `enabled_modules`、`module_settings`。全量字段与默认值见数据契约第二节。
- `LocationNode` 归一化坐标 0～100、危险等级 0～5、邻接/跨区信标、局部天气和无音区标记；`RegionPack` 保留主题色、底图、节点和来源。`ChannelBinding` 包含 `channel_type`、`enabled`、`bot_uid`、`api_key`、`target_id`、`bound_session_umo`、`persona_mode`（默认 `takeover`，也可 `append`）；`CharacterProfile` 支持多绑定、`dormant` 暂离、动态位置与三项 0～100 数值、认知与人设字段；`VisualProfile` 的头像、光环与当前穿搭均数据驱动。保留适用实体的 `locked_fields`；头像/底图本地引用为 `asset://<asset_name>`。
- `PLAYER_ID = "player"`，`PlayerProfile.id: str = "player"`；凡角色对玩家，`RelationEdge` 只能是角色 → 玩家，角色间互评同表。默认地点 `jinzhou_safehouse` 由内容包导入层做缺失回退，不从内核硬编码角色业务。`WorldEvent` 包含 `scene_mode`（`in_person` 默认 / `remote`）、`planned_moves`、`is_public`（默认 `False`）、参与者、剧场、里程碑、追踪。完整交付 `RelationEdge`、`StoryArc`（进度 0～100）、`SecretDiary` 和 `PlayerTodo`（可选 `due_time_iso`）。
- 来源、活跃层级、天气、地点、分类等是开放字符串，推荐常量集中定义；关系阶段固定五档 `stranger` → `acquaintance` → `trusted` → `close` → `bonded`，额外标签写 `tags`。`SettingFieldSpec` 只允许 `bool/int/float/string/text/select/time`，中文 `label` 必填，`options` 用 `Field(default_factory=list)`，保留 `description/default/min_val/max_val`；不设 `provider` 类型，模型选择由 `manifest.llm_purposes` 管理。`UIPanelSpec` 含 `id/title/icon/order/module_js/badge_key`；`LogRecord` 含 `ts_iso/level/module/trace_id/event/message/detail/traceback`。
- `CONTRACT_VERSION="2.0"`、`EventNames` 与 `PAYLOAD_MODELS` 完整映射如下。表内省略类型，必须按数据契约第五节定义类型、默认值及 Literal；必填字段不设兜底默认。

| 常量 / 事件 | 必填字段 | 可选字段 |
|---|---|---|
| `WORLD_BOOTED` / `world.booted` | `world_time_iso, tick_count` | `loaded_modules` |
| `WORLD_TICK_BEFORE` / `world.tick.before` | `tick_id, world_time_iso, trace_id` | `god_drop, dry_run` |
| `WORLD_SCENE_FRAMED` / `world.scene.framed` | `tick_id, region_id, location_id, scene_mode, participants, trace_id` | `planned_moves, category` |
| `WORLD_SCENE_PLAYED` / `world.scene.played` | `tick_id, location_id, participants, mini_scene, trace_id` | `scene_mode` |
| `WORLD_EVENT_COMMITTED` / `world.event.committed` | `event_id, tick_id, region_id, location_id, category, participants, is_public, trace_id` | `is_milestone, summary` |
| `WORLD_PROACTIVE_REQUESTED` / `world.proactive.requested` | `character_id, event_id, reason, urgency, dry_run, trace_id` | `suggest_image, image_scene_hint` |
| `WORLD_MEDIA_REQUESTED` / `world.media.requested` | `character_id, event_id, media_type, scene_hint, dry_run, trace_id` | `channel_type, caption_hint` |
| `WORLD_DAY_ENDED` / `world.day.ended` | `ended_world_date, new_world_date, skipped_days, trace_id` | `dry_run` |
| `CHAT_BEFORE_LLM` / `chat.before_llm` | `character_id, session_umo, persona_mode, is_face_to_face, character_memory_digest` | `location_id, trace_id` |
| `CHAT_IDLE_SUMMARY` / `chat.idle_summary` | `character_id, session_umo, messages, trace_id` | `idle_minutes` |
| `CHARACTER_MOVED` / `character.moved` | `character_id, from_location_id, to_location_id, source_module` | `event_id, trace_id` |
| `RELATION_CHANGED` / `relation.changed` | `source_id, target_id, old_stage, new_stage, affection, trust, affection_delta, trust_delta, source_module` | `trace_id` |

- **对话注入闭环**：与 [M5 对话反哺](../../05-interaction-and-media/01-chat-bridge/README.md)、[M5 主动联系](../../05-interaction-and-media/02-proactive-messenger/README.md)及 [M7 宿主钩子](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md) 约定：`main.py` 在 `on_llm_request` 拦截并匹配启用绑定后，**先**由 `mod_chat_bridge` 组装角色隔离摘要，按位置判断面对面/远程并注入 `system_prompt`（`takeover` 前置人设保留 `livingmemory` 等追加区块，`append` 仅追加状态与记忆），**再**以五项必填字段齐全的载荷发布 `chat.before_llm`，通知 `mod_proactive` 清零该角色未回复计数及其他订阅卡带；不匹配不注入，不用发布空摘要来触发注入。
- `RouteSpec` 含 `method: Literal["GET","POST"]`、无前导斜杠的相对 `path`、`handler`、中文 `description`、默认 `False` 的 `require_debug`；handler 为 `async (params, body) -> tuple[int, dict]`，不接触 AstrBot HTTP 对象，由 M7 薄壳按 API 契约包裹真实 HTTP 状态、统一门禁。
- 定义无状态插槽协议：`ChannelAdapter` 的 `send_text(binding,text)`、`send_image(binding,image_bytes,filename,caption="")`、`health_check(binding)`、`send_test_handshake(binding)` 均显式传 `ChannelBinding`，不得缓存角色密钥；`MediaProvider` 与 `ContentSource` 为对应的强类型 `Protocol`，不将某家媒体/采集服务写死在契约里。
- `WorldModule` 声明 `id/name/description/route_namespace`、`setup`、`register_routes(bus)`、`web_routes() -> list[RouteSpec]`、`settings_schema/ui_panels/llm_purposes`。前六个命名空间固定 `world_packs/director/chat_bridge/content_compiler/proactive/visual_nai`，不带 `mod_`；由薄壳组装 `console/mod/{route_namespace}/{spec.path}`。

## 5. 完成定义与验收标准（DoD）

- [ ] 验证依赖可复现、开放字段和 `ext` 往返不丢、模型容器默认值不共享、超范围核心值拒绝，并核对所有默认值、推荐常量及绑定/素材/事件字段。
- [ ] 枚举验证 12 个标准载荷映射，逐字段检查缺必填与错误类型（包括主动联系 6 项、注入 5 项）；用契约替身验证仅绑定会话先注入再发通知、`takeover` 保留旧记忆。
- [ ] 验证七种设置类型与独立 `options`，拒绝 `provider`；离线调用 `RouteSpec` handler，核对方法、无前导斜杠相对路径、调试标志、Protocol 与基类声明。
- [ ] 验收不使用占位测试。按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

按 §1 建议分派；PR 列明公开字段/签名和离线验证结果。除独立 M1.4 外优先合并本 PR，再放行 [M1.2 事件总线与注册表](../02-event-bus-and-registry/README.md) 与 [M1.3 日志](../03-logger/README.md)。推送前请用户审阅确认，PR 不附内部审阅文本。
