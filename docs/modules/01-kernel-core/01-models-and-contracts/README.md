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
冻结方案 A 的依赖；逐字段落实开放式 Pydantic v2 模型、PLAYER_ID、12 个强类型载荷、RouteSpec、通道/媒体/采集源 Protocol 与 WorldModule 生命周期。在本任务冻结 PromptInterceptContext / PromptInterceptor 签名，定义由 M1.2 落在 kernel/registry.py。签名和字段按契约，不用空默认值掩盖必填项。给扩展点和命名空间边界写详细中文注释。离线验证模型与路由，向下游交付接口签名及实证。
```

## 4. 详细功能规格与防踩坑红线

- 冻结方案 A，核心第三方运行依赖仅 `pydantic>=2.0` 与 `aiohttp`；SQLite 用标准库 `sqlite3`，零新增第三方驱动。`pytest`、`pytest-asyncio`、`pytest-xdist` 只列入测试依赖。开放实体继承 `ExtensibleModel`，`ConfigDict(extra="allow")`，显式 `ext: dict[str, Any] = Field(default_factory=dict)`；核心字段强校验，卡带扩展写命名空间 `ext`，不得擅改核心字段。
- `WorldState`：内部模式 `realtime`（1x）/`accelerated`/`paused`（API 将 `accelerated` 映射为 `scaled`）；`speed_multiplier` 默认 `1.0`（1.0～48.0），`tick_interval_minutes` 默认 90（5～1440）。巡航字段：`low_power_enabled: bool = True`、`low_power_idle_hours: int = 48`（正整数）、`low_power_multiplier: float = 3.0`（1.0～48.0）、`last_player_activity_at_iso: str = ""`（现实墙钟）。`low_power_mode` 与 `effective_tick_interval_minutes` 是状态接口派生值，不是存储字段。闲置反哺默认 10 分钟（1～120）、冷却 120 分钟（5～1440）、勿扰 01:00～08:30、每日主动 4（0～30）/发图 2（0～15）、连续未回复 2（1～5）；世界 ISO 时间 +08:00。`debug_mode`/`dry_run_mode` 默认关、`log_level` 默认 `INFO`，调试关闭时不启用演练；`model_routes` 为开放字典（`director`/`actor`/`compiler` 默认空，跟随 AstrBot），支持 `enabled_modules`、`module_settings`。全量字段与默认值见数据契约第二节。
- `LocationNode` 归一化坐标 0～100、危险等级 0～5、邻接/跨区信标、局部天气和无音区标记；`RegionPack` 保留主题色、底图、节点和来源。`ChannelBinding` 包含 `channel_type`、`enabled`、`is_primary: bool = False`、`bot_uid`、`api_key`、`target_id`、`bound_session_umo`、`persona_mode`（默认 `takeover`，也可 `append`）与 `ext`；每角色最多启用一个主绑定。`CharacterProfile` 支持多绑定、`dormant` 暂离、动态位置与三项 0～100 数值、认知与人设字段；`short_term_goal: str = ""` 及 `aftermath_hook: str = ""` 属于可回滚角色动态态。`VisualProfile` 的头像、光环与当前穿搭均数据驱动。保留适用实体的 `locked_fields`；头像/底图本地引用为 `asset://<asset_name>`。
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
| `WORLD_PROACTIVE_REQUESTED` / `world.proactive.requested` | `character_id, event_id, reason, urgency, dry_run, trace_id` | `suggest_image, image_scene_hint, target_binding_index` |
| `WORLD_MEDIA_REQUESTED` / `world.media.requested` | `character_id, event_id, media_type, scene_hint, dry_run, trace_id` | `channel_type, caption_hint, target_binding_index, target_binding_ref` |
| `WORLD_DAY_ENDED` / `world.day.ended` | `ended_world_date, new_world_date, skipped_days, trace_id` | `dry_run` |
| `CHAT_BEFORE_LLM` / `chat.before_llm` | `character_id, session_umo, persona_mode, is_face_to_face` | `location_id, trace_id` |
| `CHAT_IDLE_SUMMARY` / `chat.idle_summary` | `character_id, session_umo, messages, trace_id` | `idle_minutes` |
| `CHARACTER_MOVED` / `character.moved` | `character_id, from_location_id, to_location_id, source_module` | `event_id, trace_id` |
| `RELATION_CHANGED` / `relation.changed` | `source_id, target_id, old_stage, new_stage, affection, trust, affection_delta, trust_delta, source_module` | `trace_id` |

- `world.tick.before` 与 `chat.before_llm` 均为纯通知，不消费订阅返回值，不通过通知回填状态或 Prompt。`chat.before_llm` 仅允许表中六项（`extra="forbid"`）：四项必填，`location_id` / `trace_id` 默认空串；不携带宿主请求、Prompt 或私密记忆摘要。`TargetBindingRef` 只含 `channel_type: str`、`bot_uid: int | None`、`target_id: str`、`bound_session_umo: str`；主动文字触发配图时同时透传此对象与零基 `target_binding_index`，两项均空只用于独立媒体请求。
- **Prompt 改写协议**：本任务冻结以下签名，由 [M1.2](../02-event-bus-and-registry/README.md) 在 `kernel/registry.py` 定义并实现注册。

  ```python
  @dataclass(frozen=True)
  class PromptInterceptContext:
      character_id: str
      session_umo: str
      persona_mode: Literal["takeover", "append"]
      is_face_to_face: bool
      location_id: str = ""
      trace_id: str = ""

  class PromptInterceptor(Protocol):
      id: str
      priority: int

      async def intercept_system_prompt(self, ctx: PromptInterceptContext, system_prompt: str) -> str:
          ...  # 仅返回下一阶段 Prompt，不接收宿主请求对象
  ```

- **对话注入闭环**：`mod_chat_bridge` 在 `setup()` 注册拦截器、`teardown()` 注销；M7 的 `main.py.on_llm_request` 命中启用绑定后才构造上下文。拦截链按 Registry 快照执行：`priority` 降序，同优先级按注册顺序；先改写 `req.system_prompt`，后发布一次 `chat.before_llm`。`takeover` 前置人设并保留原 Prompt 和 `livingmemory` 等追加区块，`append` 只追加状态卡。`mod_proactive` 订阅以清零该角色未回复计数并刷新活跃时间；若未启用，由薄壳经内核入口更新活跃时间。
- `RouteSpec` 含 `method: Literal["GET","POST"]`、无前导斜杠的相对 `path`、`handler`、中文 `description`、默认 `False` 的 `require_debug`；handler 为 `async (params, body) -> tuple[int, dict]`，不接触 AstrBot HTTP 对象，由 M7 薄壳按 API 契约包裹真实 HTTP 状态、统一门禁。
- 定义无状态插槽协议：`ChannelAdapter` 的 `send_text(binding,text)`、`send_image(binding,image_bytes,filename,caption="")`、`health_check(binding)`、`send_test_handshake(binding)` 均显式传 `ChannelBinding`，不得缓存角色密钥；`MediaProvider` 与 `ContentSource` 为强类型 `Protocol`。通道适配器及持有外部连接的自建客户端声明幂等 `async def close(self) -> None`，只关闭自有资源，不关闭借用的宿主资源。
- `WorldModule` 声明 `id/name/description/route_namespace`、`setup`、`async def teardown(self) -> None`、`register_routes(bus)`、`web_routes() -> list[RouteSpec]`、`settings_schema/ui_panels/llm_purposes`。`teardown()` 对称撤销注册和订阅、释放自有资源，部分 `setup()` 失败也能调用，重复调用无副作用。首发六个命名空间固定 `world_packs/director/chat_bridge/content_compiler/proactive/visual_nai`，不带 `mod_`；由薄壳组装 `console/mod/{route_namespace}/{spec.path}`。
- **架构守护蓝图**：获准后在 `tests/test_architecture_guardrails.py` 用 Python AST 检查卡带绝对/相对导入均零互 `import`、生产代码零硬编码首发角色 ID 或主机绝对路径；`EventNames` 与 `PAYLOAD_MODELS` 双向精确对齐，严格为数据契约指定的 12 项及对应模型，无漏映射、孤立映射或重复事件。最简 GitHub Actions 蓝图：`push` / `pull_request` 触发一个 Python job，检出、安装项目与测试依赖，运行 `python -m pytest -q tests/test_architecture_guardrails.py`，不依赖 AstrBot、外部服务或密钥；启用后设为必过门禁。本轮只同步蓝图，不新建测试或 workflow。

## 5. 完成定义与验收标准（DoD）

- [ ] 验证仅有两项核心第三方运行依赖、无 SQLite 第三方驱动；开放字段和 `ext` 往返不丢、默认容器不共享、超范围核心值拒绝，核对四项巡航字段、角色短期目标和余波、主绑定默认值。
- [ ] 逐字段核对 12 个载荷的必填/可选与类型，验证 `world.tick.before` 只通知、`chat.before_llm` 四必填两可选并拒绝额外字段；用替身验证仅启用绑定先拦截再通知、`takeover` 保留旧记忆、目标绑定引用不带密钥。
- [ ] 验证七种设置类型与独立 `options`、拒绝 `provider`；离线核对 `RouteSpec`、拦截器、适配器及客户端 `close()`、`WorldModule.teardown()`，验证部分初始化和重复清理不重复释放自有资源、不关闭借用资源。
- [ ] 守护的三类断言逐项留存离线证据；获准落地后核对本地命令与 CI 绿灯，未落地不得写成 CI 已通过。
- [ ] 验收不使用占位测试。按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

按 §1 建议分派；PR 列明公开字段/签名和离线验证结果。除独立 M1.4 外优先合并本 PR，再放行 [M1.2 事件总线与注册表](../02-event-bus-and-registry/README.md) 与 [M1.3 日志](../03-logger/README.md)。推送前请用户审阅确认，PR 不附内部审阅文本。
