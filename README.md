# ✦ 索拉里斯世界引擎（Solaris World Engine）

> AstrBot v4 插件：`astrbot_plugin_solaris_world` · 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`

一个以《鸣潮》（索拉里斯-3）为世界观底座、支持跨世界角色与多角色持续自主演化的 AstrBot 插件框架。

## 安装与首次绑定

本地已验证的宿主版本是 AstrBot `4.30.0-beta.2`。将完整插件目录安装到 `data/plugins/astrbot_plugin_solaris_world/`，让 `main.py`、`metadata.yaml`、`_conf_schema.json`、`requirements.txt` 与 `kernel/`、`modules/`、`world_packs/`、`views/` 位于同一层。在插件管理中加载插件，打开「索拉里斯世界控制台」。首次加载会建立数据库并导入世界包。想先浏览世界，可在启动配置中关闭自动心跳，在设置中心选好模型后再开启。

1. 在 VoceChat 为每个角色创建独立 Bot。将 Bot 密钥保存在本地，绑定时填入对应角色。
2. 在 AstrBot 的 VoceChat 适配器里为每个 Bot 新建平台实例，分配独立的 Webhook 收信端口。设置该 Bot 的 Webhook 后，先从手机给它发一条私聊，让 AstrBot 建立会话。插件启动配置里的 `vocechat_base_url` 是所有角色共用的发信服务地址，默认 `http://127.0.0.1:3000`。
3. 打开「索拉里斯世界控制台 → 设置中心」，选择角色与已有私聊，核对 Bot UID、目标用户和本地密钥，选择「全权接管人设」或「仅追加状态卡」并保存。开启调试模式后可测试连通性，勾选握手会向该用户实际发信。

## 核心特点

- **微内核 + 可插拔卡带架构**：`kernel/` 提供开放数据模型、六类注册插槽（模组、Prompt 拦截器、通道、媒体、采集源、前端面板）和独立的异步事件总线（12 个强类型事件）、脱敏滚动日志、安全本地素材托管与控制台服务层。Prompt 改写走拦截链，`chat.before_llm` 只发通知，不广播私密记忆；卡带互不导入，坚持「角色 = 数据」。
- **首发 11 份纯 JSON 世界包**：1 份玩家、2 个大区（瑝珑·今州、黑海岸）、6 名角色（调月莉音与今州五女）、1 份序幕暗线、1 份初始关系。`world_packs/relations.json` 采用 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`，包含 `rio → player`、`jinhsi ↔ changli/sanhua`、`yangyang ↔ jinhsi/sanhua/changli`、`sanhua → rio`（察觉异界微弱异常频率）、`yinlin → jinhsi/changli`。首次导入在事务中写入，重导用 `INSERT OR IGNORE`，不覆盖已有动态关系；内容支持字段级人工锁与自动编译。
- **SQLite 方案 A 与安全读档**：标准库 `sqlite3` + `asyncio.Lock` + `asyncio.to_thread`，零外部数据库驱动；`isolation_level=None` 下显式执行 `BEGIN IMMEDIATE / COMMIT / ROLLBACK`，迁移用 `sqlite3.complete_statement` 拆句，禁用 `executescript()`。快照以 `zlib` 压缩业务状态到 `payload_blob`，记录格式版本，不带冗余调试 Trace；目标缺失返回 `404`，有效目标先建保护性备份再恢复。`proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`player_profile` 保留，严禁对回滚表建立 `FOREIGN KEY`。
- **多角色运行边界**：推演在单事务内落盘事件、角色和关系；私聊仅注入该角色可见的记忆。会话绑定同时校验同角色数组内重复与跨角色启用绑定占用（`409 SESSION_BINDING_CONFLICT`，停用不占跨角色名额），同次主动图文锁定同一目标。现实墙钟与游戏世界日分工，支持低功耗巡航、推演超时熔断及幂等停机；演练只读，不落盘、不外发。
- **《鸣潮》盘古终端风格可插拔控制台**：内置 AstrBot 原生 WebUI 面板，支持浅色/深色双主题自动同步、大区动态氛围色、60fps 交互式拓扑地图（支持一键自动舒展排版与本地底图上传）、暗线进度与待办管理、日常纯净模式与开发者调试模式（含实时日志与一键脱敏排障包）。

## 架构蓝图与模板（`docs/`）

- [01_ARCHITECTURE.md](./docs/arch/01_ARCHITECTURE.md) — 微内核与可插拔卡带总架构（含 VoceChat 收/发双地址图解与真机对接速查）
- [02_DATA_CONTRACT.md](./docs/arch/02_DATA_CONTRACT.md) — 开放式数据模型、12 事件强类型载荷、关系方向铁律、双时钟口径与安全读档规范（16 张核心／扩展表 + 1 张迁移表（`schema_migrations` 只保留、不回滚））
- [03_API_CONTRACT.md](./docs/arch/03_API_CONTRACT.md) — AstrBot v4 前后端真实接线规范、Bridge SDK 自包含示例与 6 张卡带接口协议
- [04_UI_SPEC.md](./docs/arch/04_UI_SPEC.md) — 《鸣潮》盘古终端风格前端设计规范（含防 XSS 安全红线与纯净/调试双态）
- [05_SESSION_PLAYBOOK.md](./docs/arch/05_SESSION_PLAYBOOK.md) — 四阶段开发顺序、全局协作准则与模块树总调度入口
- [模块任务树（docs/modules/）](./docs/modules/README.md) — 按 7 主模块 / 25 子模块拆分的树状实施提示词与 GitHub 分派入口
- [SERVER_HANDOFF.example.md](./docs/SERVER_HANDOFF.example.md) — 脱敏服务器部署交接模板（真实环境参数仅本地保管，严禁提交仓库）

## 开发进度（新一轮高标准重写）

- [ ] **M1 微内核地基**：依赖声明、开放模型与 12 事件强类型铁契约、路由声明协议（`RouteSpec`）、强校验事件总线、全链路脱敏滚动日志、与前端对齐的注册表、安全本地素材托管、控制台服务层、单事务原子迁移与时光机读档（16 张核心/扩展表 + 1 张 `schema_migrations` 迁移表，共 17 张表；迁移记录不随剧情回滚）
- [ ] **M2 运行底座**：双时钟时间与天气状态机（含停机防风暴）、多模型动态路由、无状态 VoceChat 私聊通道（三步传图）
- [ ] **M3 内容包与编译器**：11 份首发世界内容包（含初始关系）、内容热加载与绑定双重去重、联网/Wiki（防 SSRF）/视频内容自动编译
- [ ] **M4 世界导演引擎**：3 步深度推演（临期待办、角色知情边界、复合原子结算）、后台微型剧场、跨日合并日结、暗线与私密日记
- [ ] **M5 对话与视觉联动**：Prompt 拦截器注入状态卡、按水位线增量反哺、主动图文同目标发送并按送达结果成对回写、Danbooru + NAI 5 生图联动
- [ ] **M6 《鸣潮》主题前端控制台**：可插拔前端外壳、五大核心面板（含暗线/待办/主动与生图记录）与纯净/调试双态体验
- [ ] **M7 薄壳总装与集成验证**：`metadata.yaml`、`_conf_schema.json`、`main.py` 薄壳总装与全链路端到端集成测试
