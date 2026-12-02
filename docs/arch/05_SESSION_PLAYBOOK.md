# 《索拉里斯世界引擎》v2.0 模块开发顺序与交付验收手册（SESSION_PLAYBOOK）

> 对应架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`
> 优先级声明：**本手册如与仓库根目录 `AGENTS.md`（协作分工规范）存在任何冲突，一律以 `AGENTS.md` 为准！**
> 仓库基准路径：当前项目根目录（所有文件均使用相对路径，如 `docs/arch/`、`kernel/`、`modules/`）
> 架构规范目录：`docs/arch/` · 脱敏服务器模板：`docs/SERVER_HANDOFF.example.md`
> 质量原则：**追求清晰、优雅、简洁、低耦合、易维护、易配置、易使用、尽量少 Bug、高性能**（不设死板代码行数限制，具体文件篇幅与拆分方式由主模型按职责单一和清晰度自主判断优化，严禁为凑行数把代码挤成一团）。

---

## 一、必要的开发先后顺序与通用准则

> **执行策略由主模型自主判断**：本手册不再限定“分会话还是单会话”等固定方式，主模型可根据上下文容量、任务复杂度与本机资源，自行决定串行、并行子代理或分阶段推进，只需严格遵守下方**模块依赖先后顺序**与**通用协作准则**即可。

### 1. 必须遵守的模块开发先后顺序

```text
阶段 1（地基，必须最先完成）
  └─ M1 微内核地基与铁契约 ──▶ 单元测试 100% 通过后，方可进入阶段 2
        │
        ▼
阶段 2（依赖 M1；两者互不依赖，可并行）
  ├─ M2 双时钟、动态模型路由与无状态通道底座
  └─ M6 《鸣潮》主题可插拔前端控制台（仅依赖 03/04 接口与 UI 契约，可与 M2 并行）
        │
        ▼（等 M2 验收通过后进入阶段 3）
阶段 3（依赖 M1 + M2；三者同层互不 import，可并行）
  ├─ M3 世界内容包卡带、内容自动编译器与首发内容包
  ├─ M4 世界导演引擎卡带（3 步推演、微型剧场、暗线、日记）
  └─ M5 对话反哺、主动聊天与 NAI 视觉三张独立卡带
        │
        ▼（等 M1~M6 全部验收通过后进入阶段 4）
阶段 4（总装、全链路验收与确认后实机测试）
  └─ M7 薄壳总装（metadata.yaml / _conf_schema.json / main.py）与端到端集成测试
        └─ 全部测试通过后先停下来用大白话向用户汇报验收结果
        └─ 经用户明确确认后，再按本地提供的真实服务器交接文档部署至主机 A 实机测试
```

### 2. 全局协作与工程准则（主模型及所有子代理共同遵循）
1. **质量、架构与子代理编排红线**：
   - 架构和层次追求**清晰、优雅、简洁、低耦合、易维护、易配置、易使用、尽量少 Bug、高性能**；不设死板的代码行数限制，由主模型按职责清晰原则自主优化（派发给每个子代理时都要强调这些要求）；必须符合仓库规范；
   - 主线程负责统筹编排（arrangement）与阶段验收以节省上下文、减少上下文污染，具体查文件、写代码、改配置与跑测试等干活任务交给子代理执行（在符合 `AGENTS.md` 委派规范的前提下并行无上限）；
   - **单向依赖**：同层业务卡带（`modules/`）之间**严禁互相 `import`**，只通过微内核 `EventBus` 与 `Registry` 协作；
   - **角色 = 数据**：后端卡带与前端代码内**严禁按具体角色 `id`（如 `if character_id == "rio"`）写死分支**；
   - **路径跨平台**：严禁写死主机绝对路径（如 Linux 用户目录），数据目录与协同插件缓存均按插件相对目录自动推导并支持配置项覆盖。
2. **前端与沟通规范**：
   - 前端风格要美观、动画 60fps 丝滑、精致优雅、直观符合直觉、尽量无排版错位/溢出，并在 1440px / 1024px / 390px 三档视口与浅深双主题实测验收；
   - 与用户对话使用**简单易懂的大白话**，重要概念讲明白，**所有插件名、配置项必须附上中文**，不要只给英文；遇到意图模糊时先确认再推进。
3. **测试、工具与内存保护**：
   - 测试可充分利用多核并行执行（如 `pytest -n`），运行前先根据本机可用内存与 CPU 核数计算安全并发 worker 数，**峰值内存占用不超过 90%**；
   - 需要下载的本地工具优先放在当前项目的 `/tools` 目录下（已被 `.gitignore` 忽略）。
4. **PR、云端推送与主机部署红线**：
   - 发现的 Bug 与前端问题按提交 PR 的高标准认真修复；大 PR 可拆成小 PR 方便审阅，不含内部审阅文本，末尾附建议合并顺序；
   - **往云端（GitHub）推送任何内容前必须先让用户审阅确认**；
   - **项目完成后可部署到主机 A 进行实机测试，但必须先汇报验收结果并征得用户确认后再部署**（确认部署阶段**允许代建调月莉音等角色的 VoceChat 独立 Bot 账号**并协助完成绑定；但严禁修改用户本地私钥原文件权限）。

> **萌新把关小抄（随时可用）**：
> - **怕理解歪了，先发这句**：`动手写代码前，先用大白话复述一遍你理解的意思，等我确认没歪再开始做。`
> - **写完收尾验收，必发这句**：`请把所有单元测试跑一遍给我看结果，并用大白话告诉我改了哪些文件、怎么验证尽量没 Bug。`

---

## 二、M1～M7 各模块详细交付清单与验收红线

---

### M1：微内核地基、12 事件铁契约、事件总线、脱敏日志、素材托管、控制台服务与数据库
- **依赖前置**：无（必须最先完成）
- **必读架构规范**：`docs/arch/01_ARCHITECTURE.md`、`docs/arch/02_DATA_CONTRACT.md`、`docs/arch/03_API_CONTRACT.md`
- **核心产出**：`pyproject.toml`、`requirements.txt`、`kernel/models.py`、`kernel/contracts.py`、`kernel/event_bus.py`、`kernel/registry.py`、`kernel/logger.py`、`kernel/assets.py`、`kernel/console_service.py`、`kernel/migrations/001_init.sql`、`kernel/database.py`、`modules/base.py`、`tests/test_m1_kernel.py`

#### 交付清单与必守防踩坑红线
1. **`pyproject.toml` & `requirements.txt`**：声明核心依赖（`pydantic>=2.0`、`aiohttp`）与测试依赖（`pytest`、`pytest-asyncio`、`pytest-xdist`），确保任何新环境一键可复现测试。
2. **`kernel/models.py`**：严格按 `02_DATA_CONTRACT.md` 实现全部 Pydantic v2 开放式模型（继承 `ExtensibleModel` 带 `ext` 扩展槽、开放式类型、`speed_multiplier` 范围 `ge=1.0, le=48.0`、`chat_idle_summary_minutes` 默认 `10`、`ChannelBinding` 含 `persona_mode`、`PlayerProfile` 含 `id: str = "player"`、`WorldEvent` 含 `scene_mode`/`planned_moves`/`is_public`、`model_routes` 动态字典、`debug_mode`、`log_level`、`dry_run_mode`、`dormant` 暂离档、`background_image_url` 与 `avatar_url` 支持 `"asset://..."`、`SettingFieldSpec` 仅保留 7 种类型不含 `"provider"` 且 `options` 用 `Field(default_factory=list)`、`UIPanelSpec`、`LogRecord`）。
3. **`kernel/contracts.py`**：跨会话铁契约——
   - 定义内置推荐值常量与全局常量 `PLAYER_ID = "player"`；
   - 定义 `EventNames`（12 个标准事件名常量）及 **全部 12 个标准事件的强类型 Pydantic 载荷模型（`PAYLOAD_MODELS`）**，严格按 `02_DATA_CONTRACT.md` 第五节实现（特别是 `ProactiveRequestedPayload` 必填 6 项 + 可选 `suggest_image`/`image_scene_hint`，以及 `ChatBeforeLLMPayload` 必填 5 项含 `persona_mode`，必填项不得用空默认值掩盖漏传）；
   - 定义 `RouteSpec`（`method`、`path`、`handler`、`description`、`require_debug`），统一卡带 HTTP 路由解耦签名 `async def(params, body) -> tuple[int, dict]`；
   - 定义**无状态** `ChannelAdapter`（每方法显式传入 `binding: ChannelBinding`）、`MediaProvider`、`ContentSource` 三个 Protocol 抽象接口。
4. **`kernel/event_bus.py`**：清晰优雅的异步事件总线，支持优先级订阅、单处理器异常隔离与自动日志；
   - `on(event_name, handler=None, priority=0)` 同时支持 `bus.on("事件名", fn)` 与 `@bus.on("事件名")` 装饰器两种写法，且校验事件名合法；
   - `publish(event_name, payload)` 对 `PAYLOAD_MODELS` 中的标准事件真正执行 Pydantic 强校验（缺必填字段或类型错误立刻抛错）。
5. **`kernel/logger.py`**：结构化滚动日志系统（JSONL 5MB×5 + 500 条内存环 + 桥接 AstrBot 主日志 + `trace_id` + 查询 + 清空/可选归档 + 一键脱敏排障包）；
   - 全链路正则脱敏覆盖 `detail`、`message`、`traceback`、JSONL 落盘文件与 `export_diagnostic_pack()` 排障包（掩码 `api_key=`、`x-api-key:`、`Bearer `、`token=`、`secret=`、`sk-`、`tvly-`、`ghp_/gho_`），**严禁误杀普通中文长句**；
   - `tail_lines()` 必须正确读取 `≤64KB` 小文件，绝不返回空字符串；
   - 轮转按 **UTF-8 字节数**计算体积，且 `max_files=5` 时当前文件 + 历史文件总数严格 ≤ 5 份（总占用 ≤ 25MB）。
6. **`kernel/assets.py`**：安全本地素材托管（供角色头像与大区底图使用）——数据目录由外部传入（支持跨平台自动推导），白名单 `png/jpg/jpeg/webp`，限制 **Base64 解码后真实字节 ≤ 5MB**，必须校验图片真实**文件头魔数（Magic Bytes）**，严格防路径穿越，上传返回 `{asset_name, asset_url: "asset://<asset_name>", size_bytes}`，读取返回 `{filename, mime_type, data_url}`。
7. **`kernel/console_service.py`**：控制台主干与调试接口聚合服务（实现 `03_API_CONTRACT.md` 第二节全部主干/快照/素材/调试/日志清空归档接口，统一执行 `debug_mode` 403 门禁与密钥脱敏，与 AstrBot HTTP 框架解耦，供离线测试与 M7 薄壳直接调用）。
8. **`kernel/registry.py`**：五大统一注册表；`manifest()` 返回字段与 `03_API_CONTRACT.md` 和 M6 前端 `settings.js` 100% 对齐：`contract_version`、`panels`、`modules`（每项含 `id`、`route_namespace`、`name`、`desc`、`enabled`、`settings_schema`）、`llm_purposes`（每项含 `key`、`label`、`desc`）、`channels`、`media_providers`、`content_sources`。
9. **`kernel/migrations/001_init.sql` & `kernel/database.py`**：
   - SQLite WAL 模式 + **`schema_migrations` 单事务原子迁移（严禁使用隐式自动提交的 `executescript()`，半途失败必须整份回滚）** + 全部 16 张表与复合索引（含 `proactive_logs` 完整字段：`character_id`/`event_id`/`kind`/`status`/`reason`/`summary`/`sent_at_iso`/`wall_date`/`is_dry_run`/`answered`/`trace_id`，及 `snapshots.is_auto`）；
   - **唯一原子状态写入、关系方向铁律与防分裂红线**：
     - 严格遵守玩家固定标识 `PLAYER_ID = "player"`，角色对玩家关系单向存为 `source_id=<character_id>, target_id="player"`，角色间互评同表共存；
     - `apply_relation_delta(...)` 在 `BEGIN IMMEDIATE` 事务内原子读改写、按来源单点限幅（导演 ±12 / 聊天 ±8）、单次事务最多升/降 1 档、保留原有 `tags`/`latest_impression`/`ext`；
     - `commit_event_with_moves(...)` 在同一事务内：① `event.scene_mode == "remote"` 且 `moves` 非空直接抛 `ValueError`；② 覆盖同一 `event.id` 时先 `DELETE FROM event_participants WHERE event_id=?` 再插新参与者；③ 移动角色时同时更新 `characters.current_location_id` 列与该行 `data_json` 内的 `current_location_id`；
     - `WorldDatabase` 可选注入 `EventBus`，在关系变动与角色移动落盘后**统一单点广播一次 `relation.changed` / `character.moved`**（不漏发也不重发）；
     - 事务级唯一私聊绑定校验：同一 `channel_type` 下非空 `bound_session_umo` 只能启用绑定给 1 个角色，**仅统计 `enabled=True` 的绑定，停用（`enabled=False`）不占唯一名额**，冲突抛特定异常供接口返回 `409 SESSION_BINDING_CONFLICT`；
   - **16 表精准安全时光机快照与自动滚动清理**：
     - 每日自动快照（`is_auto=1`）仅保留最近 **14 份**，新建自动快照时同事务自动清理超出的最旧自动快照；手动快照（`is_auto=0`）永久保留并实现 `delete_snapshot(snapshot_id)`；
     - `rollback_snapshot(snapshot_id)` 先校验目标快照存在（不存在直接抛 `KeyError`/`ValueError` 且不建空备份），确认存在后先建安全备份，再严格按 `02_DATA_CONTRACT.md` 第四节 16 表归属清单执行回滚与保留（纯剧情表完整回滚；运行配置含 `dry_run_mode`/`module_settings`、快照内存在角色的最新 `channel_bindings` 与本地头像、大区本地底图、`player_profile`、`proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`schema_migrations` 全部保留）；
   - 提供按角色隔离的记忆查询辅助方法（`query_character_visible_events` / `query_character_diaries`）以及主动联系配额/未回复清零辅助方法。
10. **`modules/base.py`**：定义 `WorldModule` 卡带基类（`id`、`route_namespace`【不带 `mod_` 前缀】、`name`、`description`、`setup`、事件订阅钩子 `register_routes(bus)`、HTTP 路由声明钩子 `web_routes() -> list[RouteSpec]`、`settings_schema`、`ui_panels`、`llm_purposes`）。
11. **`tests/test_m1_kernel.py`**：编写扎实有效的离线单元测试（严禁空测试与占位函数），逐项回归验证上述全部红线，动态控内存并发（峰值内存 <90%）跑通 100% 通过。

---

### M2：双时钟时间状态机、动态模型路由与 VoceChat 通道底座
- **依赖前置**：M1 验收通过
- **必读架构规范与前置代码**：`docs/arch/01_ARCHITECTURE.md`（重点第六节）、`docs/arch/02_DATA_CONTRACT.md`（重点双时钟口径铁律）、`kernel/{models,contracts,event_bus,registry,logger}.py`
- **核心产出**：`kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/base.py`、`kernel/channels/vocechat_dm.py`、`tests/test_m2_infra.py`

#### 交付清单
1. **`kernel/clock.py`**：
   - 严格落实**双时钟口径**：现实同步(1x)/倍速(1x~48x)/暂停推进游戏世界时间；跨午夜勿扰判断、心跳唤醒间隔（`tick_interval_minutes`）均严格按**现实墙钟时间（+08:00）**计算；
   - **高倍速跨多日防爆与停机防追赶风暴**：提供清晰的跨日判定返回值（含 `day_changed`、`ended_world_date`、`new_world_date`、`skipped_days`），单次心跳即使跨越多天也只触发 1 次合并跨日事件；提供重启平滑对齐方法（停机数小时后重启仅平滑推进当前时间，最多允许补跑 1 次推演，绝不循环补跑）；
   - 索拉里斯天气与无音区异常波动演进（开放式天气字符串，不写死枚举）。
2. **`kernel/llm_router.py`**：
   - 按任意用途键（director / actor / compiler 或未来新卡带声明的新用途）动态路由到 AstrBot Provider；
   - 统一剥离 `<think>`/`<thinking>` 及孤立的 `</thinking>` 残留；
   - Pydantic 强校验 + 失败带错重试 1 次 + 返回 Trace（模型/耗时/Token）+ 提供供调试模式调用的 `test_purpose(purpose)` 测速方法，并接入 `kernel/logger.py` 记录结构化日志；
   - **单一职责原则**：路由器只负责调用模型、清洗与强类型解析，**不做关系数值限幅**（限幅由 `database.apply_relation_delta` 单点统一执行）。
3. **`kernel/channels/base.py` & `vocechat_dm.py`**：
   - 实现 `kernel/contracts.py` 中的**无状态** `ChannelAdapter` 抽象接口（`send_text(binding, text)` / `send_image(binding, ...)` / `health_check(binding)` / `send_test_handshake(binding)`——严禁在实例 `self` 保存单角色 `api_key`，所有角色共用同一本机发信 `base_url` 连接池，默认 `http://127.0.0.1:3000` 并支持构造参数覆盖，确保多主角色零串号与热改 Key 秒生效）；
   - 发送本地图片严格实现 VoceChat `0.5.41` 三步接口（`/api/bot/file/prepare` → `/api/bot/file/upload` → `/api/bot/send_to_user/{uid}` 带 `Content-Type: vocechat/file`），密钥全程脱敏。
4. **`tests/test_m2_infra.py`**：Mock 测试双时钟推进、48x 单次跨多日仅合并触发 1 次、停机重启防追赶风暴、现实墙钟跨夜勿扰、孤立 `</thinking>` 剥离、JSON 自动修复重试、模型测速、多角色并发传入不同 `ChannelBinding` 零串号、VoceChat 三步传图与通道测试，动态控内存并发（峰值内存 <90%）跑通全部通过。

---

### M3：世界内容包卡带、内容自动编译器与首发内容包
- **依赖前置**：M1 + M2 验收通过（可与 M4、M5 并行）
- **必读架构规范与前置代码**：`docs/arch/01_ARCHITECTURE.md`、`docs/arch/02_DATA_CONTRACT.md`、`docs/arch/03_API_CONTRACT.md`、`kernel/{models,contracts,database,registry,logger,llm_router}.py`、`modules/base.py`
- **核心产出**：`modules/mod_world_packs.py`、`modules/mod_content_compiler.py`、`world_packs/**`、`tests/test_m3_packs_compiler.py`

#### 交付清单
1. **`modules/mod_world_packs.py`**：
   - 继承 `WorldModule`（声明 `route_namespace = "world_packs"`），实现 `world_packs/*.json` 热加载、严格校验、字段级人工锁 `locked_fields` 防覆盖、导出备份；
   - **默认地点友好兜底**：导入校验时若 `WorldState.player_location_id` 或角色默认位置 `"jinzhou_safehouse"` 不在当前已加载节点中，自动回退至首个可用安全屋/枢纽节点并记录清晰中文警告日志；
   - 通过 `web_routes()` 返回标准 `RouteSpec` 列表，声明 `03_API_CONTRACT.md` 中 `world_packs/*` 全部路由：`location/save` **同时支持单个节点对象与 `locations[]` 批量数组保存坐标**（供一键排版）；保存角色 `channel_bindings` 时调用微内核唯一私聊绑定校验（停用不占名额，冲突保留原绑定并返回 `(409, {"code": "SESSION_BINDING_CONFLICT", ...})`）；关系微调遵守 `source_id=角色, target_id="player"` 或角色互评方向；关键操作接入 `kernel/logger.py`。
2. **`modules/mod_content_compiler.py`**：
   - 继承 `WorldModule`（声明 `route_namespace = "content_compiler"`），实现 `kernel/contracts.py` 中的可插拔 `ContentSource` 采集源抽象（内置 Tavily 联网搜索、Wiki URL 抓取清洗、视频字幕/剧情文稿解析 3 种源）；
   - **Wiki URL 抓取安全红线（防 SSRF）**：抓取前严格校验仅允许 `http://` / `https://` 协议，解析目标主机并拦截 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`::1`、`fc00::/7` 等回环/私网/链路本地与云元数据地址，限制超时（≤15s）与单页下载体积（≤2MB）；
   - 编译生成 `RegionPack` / `CharacterProfile` / `StoryArc` 草案 + Diff 对比，通过 `web_routes()` 返回标准 `RouteSpec` 列表声明 `content_compiler/*` 路由（审批入库时严格保护 `locked_fields`）。
3. **高质感首发内容包 `world_packs/`**：
   - 地图：瑝珑·今州(`jinzhou.json`，鎏金 `#d4af37`/玉青 `#2fb8a6`，6~7 节点，含 `jinzhou_safehouse` 与中枢信标) + 黑海岸(`black_shores.json`，星海蓝 `#4d9eff`/莹蝶青 `#5ce1d6`，4~5 节点，经中枢信标与今州联通)；
   - 首位主角色：调月莉音(`rio.json`，`origin_type="visitor"`，来自蔚蓝档案基沃托斯，因空间/频率异常穿越到今州；`halo_mode="subtle_reactive"` 若隐若现型光环；初始关系 `stranger` 初识；贴合原作高冷克制+笨拙温柔并随 5 档关系逐步解锁亲密互动；`danbooru_tag="rio (blue archive)"`)；
   - 今州五女常驻配角：今汐(`jinhsi`)、长离(`changli`)、散华(`sanhua`，带视界察觉莉音异常频率的跨世界钩子)、秧秧(`yangyang`)、吟霖(`yinlin`)；
   - 玩家占位档案(`player.json`，含 `id="player"`) 与 序幕+初始暗线(`arcs/prologue_arrival.json`，终端加密信号初遇)。
4. **`tests/test_m3_packs_compiler.py`**：校验全部首发 JSON 通过 Pydantic 与导入测试、默认地点缺失回退兜底、`location/save` 单条与批量保存、唯一私聊绑定 409 冲突与停用不占名额、Mock 测试编译器草案/Diff/`locked_fields` 保护以及 Wiki URL 防 SSRF 拦截内网地址，动态控内存并发跑通。

---

### M4：世界导演引擎卡带（3 步推演 + 微型剧场 + 日记 + 暗线）
- **依赖前置**：M1 + M2 验收通过（可与 M3、M5 并行；严禁直接 import `mod_proactive` 或 `mod_visual_nai`）
- **必读架构规范与前置代码**：`docs/arch/01_ARCHITECTURE.md`、`docs/arch/02_DATA_CONTRACT.md`、`docs/arch/03_API_CONTRACT.md`、`kernel/{models,contracts,database,event_bus,logger,clock,llm_router}.py`、`modules/base.py`
- **核心产出**：`modules/mod_director.py`、`tests/test_m4_director.py`

#### 交付清单
1. **`modules/mod_director.py`**（继承 `WorldModule`，声明 `route_namespace = "director"`，严格遵守「角色 = 数据」红线，全部使用 `kernel/contracts.py` 常量与强类型载荷）：
   - 全局 `asyncio.Lock` 保护的 `run_tick(force_proactive=False, god_drop=None, dry_run=None)`（忽略 `dormant` 暂离角色；支持演练模式不触发真实推送；每次推演生成统一 `trace_id` 贯穿全流程结构化日志）；
   - 三级记忆金字塔拼装（**L1 导演推演读全局近 8 条事件** + **L2 近 7 天公开日结【严禁混入任何角色的私密日记】** + **L3 永久里程碑**，稳定在 4k~8k 黄金上下文）；
   - 质量优先 3 步推演：
     - Step1 定场（70%日常/20%社交波澜/10%危机；内置**最近 5 次事件防重复指纹**；**同大区可达性约束**：`in_person` 场景要求参与者与场景同大区可达，跨区必须经 `beacon` 显式写入 `planned_moves`，远程隔空联系须标 `scene_mode="remote"` 不改位置）；
     - Step2 后台微型剧场（4~6 轮对演，严格遵守 5 档关系红线、跨世界认知盲区、**各角色信息视角隔离**，以及**玩家主权与角色独立立场铁律**——角色拥有独立目标与边界，可拒绝/协商/有限配合/真诚配合，后台推演严禁替玩家说话、移动或代签承诺）；
     - Step3 结算（通过 `database.commit_event_with_moves(...)` 与 `database.apply_relation_delta(..., source_module="mod_director")` 唯一原子写入接口落盘事件、参与者索引、角色新坐标与限幅关系变动，角色对玩家关系严格写入 `source_id=角色, target_id=PLAYER_ID`；由微内核单一落点广播 `character.moved`/`relation.changed` 杜绝重复广播；若建议主动联系，仅从「非休眠且有启用 `channel_binding`」的候选角色中挑选并在 `ProactiveRequestedPayload` 显式携带全部 6 项必填字段及可选 `suggest_image` / `image_scene_hint`），按序广播强类型事件；
   - 实现第 0 幕序幕执行（重置已完成序幕受 `debug_mode` 门禁保护）；
   - 世界跨日结算（遵循双时钟防爆阀：当单次心跳跨越 1 个或多个世界日时，仅合并触发 1 次 `world.day.ended`，生成 1 份不含私密日记的 L2 公开日结 + 各主角色 1 篇独立私密日记 + 1 份自动快照【自动滚动保留最近 14 份】）；
   - 通过 `web_routes()` 返回标准 `RouteSpec` 列表声明 `director/*` 全部路由（非调试模式精简隐藏底层 trace）。
2. **`tests/test_m4_director.py`**：Mock 跑通「序幕 → 连续 3 次推演与防复读/L1 近 8 条/同大区可达/remote 场景 → 结算原子同步坐标与 `event_participants` → 关系边按 `角色→player` 写入 → 主动建议携带全部必填字段及配图建议且排除无绑定配角 → 演练模式 → 调试门禁 → 空投事件 → 暂离角色不参与 → 高倍速跨多日合并仅生成 1 次公开日结/私密日记/自动快照 → 并发锁拒绝重入」，动态控内存并发跑通。

---

### M5：对话反哺、主动聊天与 NAI 视觉联动三张独立卡带
- **依赖前置**：M1 + M2 验收通过（可与 M3、M4 并行；三张卡带之间严禁互相 `import`）
- **必读架构规范与前置代码**：`docs/arch/01_ARCHITECTURE.md`（重点第六节）、`docs/arch/02_DATA_CONTRACT.md`、`docs/arch/03_API_CONTRACT.md`、`kernel/{models,contracts,database,event_bus,registry,logger,clock,llm_router}.py`、`kernel/channels/vocechat_dm.py`、`modules/base.py`
- **核心产出**：`modules/mod_chat_bridge.py`、`modules/mod_proactive.py`、`modules/mod_visual_nai.py`、`tests/test_m5_bridges.py`

#### 交付清单
1. **`modules/mod_chat_bridge.py`**（声明 `route_namespace = "chat_bridge"`，严守「角色 = 数据」红线）：
   - 订阅 `EventNames.CHAT_BEFORE_LLM`：仅对匹配到角色启用中 `channel_bindings[].bound_session_umo` 的会话生效（绝不污染原有 Bot 与 QQ）；
   - **多角色记忆视角隔离**：通过 `database.query_character_visible_events(char_id, limit=6)` 与 `query_character_diaries(char_id, limit=3)` 组装 `character_memory_digest`——仅注入该角色亲历的**近 6 条**事件、所在大区公开大事件、个人里程碑及**仅该角色本人的近 3 篇私密日记**，绝不泄漏他人私密内容；
   - **兼容长期记忆插件的 `persona_mode`**：
     - `takeover`（默认）：采用「**前置注入索拉里斯完整角色人设 + 此刻世界状态 + 隔离记忆 + 5 档关系守则 + 角色独立立场铁律**，同时**保留其他插件（如 `astrbot_plugin_livingmemory` 长期记忆插件）在 `system_prompt` 中追加的记忆区块**」，绝不粗暴清空整段 `system_prompt`；
     - `append`：保留原人格仅追加世界状态卡与隔离记忆；
   - **面对面 vs 远程终端自动感知**：比对玩家与角色当前位置——同地点注入「此刻正面对面待在【某地】」，异地注入「正通过索拉里斯加密终端远程联络」；
   - 订阅 `EventNames.CHAT_IDLE_SUMMARY`（由薄壳闲置防抖定时器在默认 10 分钟无新消息后读完整多轮问答触发）：提取聊天中玩家的承诺待办、情绪与关系微调，**严禁直接 UPDATE relations**，必须统一调用 `database.apply_relation_delta(character_id, PLAYER_ID, ..., source_module="mod_chat_bridge")`（单次聊天限幅 `[-8,+8]`、最多变 1 档，由微内核单一落点广播 `relation.changed`）；
   - 通过 `web_routes()` 返回标准 `RouteSpec` 列表声明 `chat_bridge/todos` 与 `chat_bridge/todo/save`。
2. **`modules/mod_proactive.py`**（声明 `route_namespace = "proactive"`）：
   - **订阅 `EventNames.CHAT_BEFORE_LLM` 清零未回复计数**：只要玩家给某角色发了消息，立刻将该角色在 `proactive_logs` 中未回复的记录标记为已回复（`answered = 1`），防止角色因曾连续发 2 条而被永久禁言；
   - 订阅 `EventNames.WORLD_PROACTIVE_REQUESTED`：按载荷中的 `character_id` 校验角色非休眠且有启用 `channel_binding`、演练模式（`dry_run` 时记录 `status="dry_run"` 并返回预览不发手机）、**现实墙钟**勿扰时段、**现实自然日**全局主动消息总上限（`max_proactive_per_day`）与**按 `character_id` 独立计算的现实冷却时间与连续未回复停发上限**（防多角色连坐），每次决定（发送/跳过/演练/失败）均写入 `proactive_logs` 与结构化日志；
   - 调 actor 模型生成符合关系阶段的自然消息，拆分为 2~3 条短句间隔 1~3 秒，通过 Registry 查到对应 `channel_type` 的无状态 `ChannelAdapter`，显式传入该角色最新 `binding` 发出，并调用上下文回写回调（严格遵守真机规范：**绝不误用强制写 user 角色的 `append_message`**，须确保会话存在后以正确的 `assistant` 角色写入）；
   - **串联触发配图（不乱序）**：文字发送成功（或演练预览）且载荷 `suggest_image=True` 时，发布强类型 `EventNames.WORLD_MEDIA_REQUESTED` 交给 `mod_visual_nai` 异步配图；
   - 通过 `web_routes()` 返回标准 `RouteSpec` 列表声明 `proactive/logs` 与 `proactive/quota` 只读查询接口。
3. **`modules/mod_visual_nai.py`**（声明 `route_namespace = "visual_nai"`）：
   - 向 Registry 注册 `nai_image` 媒体适配器并订阅 `EventNames.WORLD_MEDIA_REQUESTED`（按**现实自然日**校验全局每日发图总上限 `max_images_per_day` 与演练模式，每次执行记录到 `proactive_logs(kind="image")` 与结构化日志，失败优雅降级为纯文字）；
   - **跨平台只读读取 Danbooru 322 条库**：缓存文件路径由注入配置传入（默认按插件相对目录推导 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`，严禁写死主机绝对路径且严禁写回），结合 `current_outfit`、`signature_traits`、**数据字段 `visual.halo_mode`**（严禁写死角色 id）与地点天气生成 NAI 5 场景词，通过注入的 NAI 回调复用 `astrbot_plugin_nai_image._generate_one(..., apply_outfit=False)` 出图发往对应无状态 `ChannelAdapter`，发图成功后通过上下文回写回调写入一条简短的图片情境锚点（如 `[发送了一张现场照片：...]`）防止角色失忆；
   - 通过 `web_routes()` 返回标准 `RouteSpec` 列表声明 `visual_nai/logs` 只读查询接口。
4. **`tests/test_m5_bridges.py`**：全量离线 Mock 单测覆盖三张卡带零互相 import、双角色私密日记/近 6 条亲历记忆严格不串、聊天反哺经唯一 `apply_relation_delta` 按 `角色→player` 落库、`takeover` 保留长期记忆追加区块、`append` 模式、面对面/远程终端感知、多角色现实墙钟冷却与未回复防连坐、**玩家回复触发 `chat.before_llm` 后自动清零未回复计数**、先发文字后触发生图串联与发图锚点回写、演练模式、分段发送、正确 assistant 回写、Danbooru 相对路径只读与 NAI 降级，以及 `proactive/*` 和 `visual_nai/*` 查询接口，动态控内存并发跑通。

---

### M6：《鸣潮》主题可插拔前端控制台
- **依赖前置**：M1 完成即可（或仅依 `03`/`04` 契约与 M2 并行）
- **必读架构规范（仓库内完全自包含，无需翻阅外部插件）**：`docs/arch/03_API_CONTRACT.md`（含已实查验证的 AstrBot Bridge SDK 完整调用示例与 6 张卡带接口）、`docs/arch/04_UI_SPEC.md`
- **核心产出**：`views/world_console/index.html`、`styles/{tokens,app}.css`、`js/{api,store,shell,map_view}.js`、`js/panels/{chronicle,characters,compiler,settings}.js`

#### 交付清单
1. **《鸣潮》盘古终端视觉灵魂**：四芒星(✦)与菱形信标纹饰、顶栏 60fps 细线声波频率实时动画、按大区丝滑切换氛围色（今州鎏金玉青 / 黑海岸星海蓝 / 未来大区自动读 `theme_accent`）、柔和圆角亚克力毛玻璃、**数据驱动的光环微光彩蛋**（读取 `visual.halo_mode === "subtle_reactive"` 触发，严禁写死角色 `id === "rio"`）；完整双主题自动同步 AstrBot 的 `<html data-theme="dark|light">`。
2. **永不锁死的可插拔外壳与统一素材加载**：
   - `api.js` 严格按 `03_API_CONTRACT.md` 封装 `window.AstrBotPluginPage`（先 `ready()`、支持 `apiGet(endpoint, params)` 与 `apiPost(endpoint, body)`、统一中文错误提示）并提供 `resolveAssetUrl()`（自动解析 `"asset://<asset_name>"` 走 `console/assets/get` 内存缓存）；
   - `shell.js` 读取 `GET console/manifest` 动态生成导航 Tab 并按需懒加载 `panels/*.js`；`settings.js` 按 `manifest.modules` 和 `manifest.llm_purposes` 自动渲染卡带开关、中文设置表单与模型热切换下拉。
3. **5 大首发面板 + 纯净/调试双态**：
   - **交互式索拉里斯拓扑地图**：SVG/Canvas 60fps 平滑缩放平移、淡雅等高线 + 直接拖拽上传本地《鸣潮》地图底图（存 `"asset://..."`）、无音区红雷达脉冲、角色头像缓动位移、同地点「此刻面对面」徽标、玩家金色星标、「✨ 一键自动舒展排版」并调用 `location/save` **批量数组**一次保存新坐标、右侧详情抽屉含**在场角色未完成待办提醒**与移动/空投/拖拽编辑节点；
   - **世界编年史与记录**：顶部可折叠**活跃暗线进度卡片栏（`active_arcs`）** + 编年史时间轴与剧本式后台微型剧场回放（`scene_mode === "remote"` 显示「✦ 终端远程连线」徽标；底层 Trace 仅调试态呈现）+ 内置副页签**「主动联系与生图记录」**（对接 `proactive/logs`、`proactive/quota` 与 `visual_nai/logs`）；
   - **角色档案、关系网、待办与日记**：角色状态三进度条、本地头像拖拽上传（`"asset://..."`）、衣橱、活跃层级切换（含「暂离休眠」）、跨世界认知词墙、关系网微调、**玩家与角色的约定待办列表（新增/完成/取消）**、信纸质感「偷看私密日记」；
   - **内容自动编译器**：联网/Wiki/视频 3 选 1 → 可视化表单 + Diff 审批；
   - **独立设置中心**：全中文萌新友好说明 + 现实墙钟/游戏世界日双时钟提示 + 闲置对话反哺分钟数设置 + 玩家自定义身份 + **VoceChat 独立 Bot 3 步绑定向导、AstrBot 已有会话下拉点选与「人设全权接管(兼容长期记忆)/追加」开关** + **时光机存档/读档/删除手动快照**（标明自动快照保留最近 14 份）+ 内容包导出 + **「开发者 / 调试模式」总开关**；
   - **日常纯净模式 vs 开发者调试模式**：默认关闭纯净沉浸（有报错仅在设置中心显示克制红点）；开启后顶栏亮起 `✦ DEBUG` 胶囊，展开「开发者调试工具箱」与「实时运行日志与一键排障台」（含筛选、`trace_id` 堆栈展开、一键复制报错、一键导出脱敏排障包、清空与归档日志）。
4. **前端安全铁律（防 XSS）与三视口实测**：所有动态内容（剧情、台词、日记、Wiki 文本、角色名、日志）一律使用 `textContent` 或严格 `escapeHtml()` 转义，严禁未转义直接拼进 `innerHTML`；零外部 CDN、零构建链，内置丰富 Mock 预览模式（含纯净态/调试态/模拟报错日志/暗线/待办/主动与生图记录），并用浏览器实测 1440px / 1024px / 390px 三档视口与浅色/深色双主题，确保美观流畅、尽量无排版错位或溢出。

---

### M7：清晰薄壳总装、全链路端到端集成验证与确认后主机 A 实机测试
- **依赖前置**：M1～M6 全部验收通过
- **必读架构规范与前置文件**：`docs/arch/01_ARCHITECTURE.md`（重点第六节）、`docs/arch/02_DATA_CONTRACT.md`、`docs/arch/03_API_CONTRACT.md`（重点第一节）、`docs/SERVER_HANDOFF.example.md`（脱敏部署结构模板；若确认部署主机 A，再读取用户本地提供的真实服务器交接文档）、项目内已完成的全部 `kernel/`、`modules/`、`world_packs/`、`views/`
- **核心产出**：`metadata.yaml`、`_conf_schema.json`、`main.py`、`README.md`、`tests/test_m7_integration.py`

#### 交付清单
1. 编写 `metadata.yaml`（严格按 `01_ARCHITECTURE.md` 第六节实查格式：`display_name`、`desc`、`views` 下对象列表含 `name: world_console`、`target: plugin_page`、`title`、`description`）、精简中文版 `_conf_schema.json`（严格包含 `02_DATA_CONTRACT.md` 第一节列出的 4 个中文启动配置项：`enabled`、`vocechat_base_url`、`danbooru_cache_path`、`auto_start_heartbeat`）并更新 `README.md`（附 3 步萌新 VoceChat 独立 Bot 接入指南，保持公开仓库脱敏规范，严禁写入任何真实 IP 或服务器账号）。
2. 编写清晰优雅的薄壳 `main.py`（不设死板行数限制，不含业务逻辑，只做启动装配与 AstrBot 接线）：
   - 按插件相对目录自动推导数据目录（`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world`）与 Danbooru 只读缓存默认路径（支持 `_conf_schema.json` 覆盖），绝不写死主机绝对路径；
   - 启动微内核（Logger + Database 自动迁移 + EventBus + Registry + AssetsManager + ConsoleService + Clock + LLMRouter + 无状态 VoceChatDM 通道适配器按 `channel_type="vocechat_dm"` 注册）；
   - 自动装配 6 张首发卡带（受 `enabled_modules` 控制）并首次初始化导入 `world_packs/`；
   - 严格按 `03_API_CONTRACT.md` 第一节 AstrBot v4 真实写法：将 `ConsoleService` 主干/调试/素材路由 + 自动遍历全部卡带 `web_routes()` 返回的 `RouteSpec`（自动拼装 `/astrbot_plugin_solaris_world/console/mod/{route_namespace}/{spec.path}` 并统一处理 `require_debug` 403 门禁），全部通过 `context.register_web_api(full_path, handler, [spec.method], spec.description)` 挂载，经 `web_request` 读入参、`JSONResponse` 返回真实 HTTP 200/400/403/404/409 状态码与统一 JSON 包裹；
   - 汇总 AstrBot 已发现会话列表供 `bootstrap.available_sessions` 下拉点选；
   - 注册基于现实墙钟间隔的定时心跳协程（启动时调用 `clock` 停机防风暴平滑对齐）、AstrBot `on_llm_request` 钩子、带防抖计时器的闲置对话反哺钩子（默认 `chat_idle_summary_minutes=10` 分钟，期间用户发新消息重置倒计时，触发时从对话管理器读取完整多轮问答），并严格按 `01_ARCHITECTURE.md` 第六节对接真实 `ConversationManager`（正确 `assistant` 角色写回，绝不误用 `append_message`）与 `astrbot_plugin_nai_image._generate_one(..., apply_outfit=False)`。
3. 编写 `tests/test_m7_integration.py`，动态按可用内存控制并发（峰值内存 <90%）跑通 M1~M7 全量单元测试与端到端集成测试（特别覆盖：6 张卡带全部 `web_routes()` 自动挂载无遗漏、真实 HTTP 403/404/409 状态码、多主角色并发零串号/记忆隔离/未回复自动清零/先文后图串联/原子状态写入、双时钟与停机防风暴、16 表安全读档、自动快照滚动清理、日志脱敏排障导出、素材 5MB 解码与 Magic Bytes 防穿越上传、Wiki URL 防 SSRF、以及完整序幕到对话反哺链路），确认全量测试 100% 通过。
4. 用通俗大白话向用户汇报完整验收结果、改动文件清单与测试结果，然后停下等待确认；**经用户明确确认后，再按本地提供的真实服务器交接文档部署到主机 A 进行实机测试**（重启服务验证日志无报错、控制台正常打开；确认部署阶段**允许代建调月莉音 VoceChat 独立 Bot 账号**并完成端口与绑定配置；未经确认绝不推送 GitHub）。
