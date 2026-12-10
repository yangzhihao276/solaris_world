# ✦ 索拉里斯世界引擎（Solaris World Engine）

> AstrBot v4 插件：`astrbot_plugin_solaris_world` · 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`

一个以《鸣潮》（索拉里斯-3）为世界观底座、支持跨世界角色与多角色持续自主演化的 AstrBot 插件框架。

## 三步接入 VoceChat

1. **为角色创建独立 Bot**。在 VoceChat 管理界面为每个需要私聊的角色创建 Bot，查看并记下该 Bot 的用户 ID（Bot UID）、Bot API Key 和接收主动私聊的玩家 UID。角色 Bot UID 用于核验绑定的 Bot 身份及密钥归属，玩家 UID 用于指定私聊收件人。密钥只保存在本地，勿写入截图、日志或公开文档。
2. **让 AstrBot 收到私聊**。在 AstrBot 的 VoceChat 聊天适配器中，为每个角色 Bot 建立独立平台实例并分配单独的可达监听端口。把 Bot 的入站 Webhook 指向 `http://<ASTRBOT_WEBHOOK_HOST>:<ROLE_WEBHOOK_PORT>/vocechat_webhook`。从 VoceChat 给角色发一条私聊，AstrBot 会识别并生成该角色会话的 UMO，也就是会话在 AstrBot 内的唯一标识。
3. **绑定角色并测试发信**。进入「索拉里斯世界控制台 → 设置中心 → VoceChat 绑定向导」，选择目标角色和上一步已有的会话，填写 `bot_uid`（角色 Bot UID）、`api_key`（角色 Bot API Key）和 `target_id`（玩家 UID）。按需选择「全权接管人设并兼容长期记忆」或「仅追加世界状态卡」。Bot UID 可留空，仍可保存绑定及进行日常私聊。在开发者调试模式运行「通道连通测试」或发送握手测试消息时，必须先填写并保存角色 Bot UID。勾选握手后，可确认测试消息是否送达目标私聊。各角色共享 `vocechat_base_url` 指向的发信 API，地址写作 `http://<VOCECHAT_API_HOST>:<VOCECHAT_API_PORT>`，每次发送使用对应角色绑定的凭据。

## 安装与部署

将插件安装到 AstrBot v4，插件目录名使用 `astrbot_plugin_solaris_world`。手动部署时，将项目放进 `<ASTRBOT_DATA_DIR>/plugins/`，并在 AstrBot 使用的 Python 环境中安装 `requirements.txt`。随后在 AstrBot 后台启用或重载插件，打开插件的「索拉里斯世界控制台」。

### 启动配置

在 AstrBot 的插件配置页修改以下六项。世界规则、卡带开关和模型路由可在控制台「设置中心」热修改。

| 配置项 | 类型与默认值 | 用途 |
|---|---|---|
| `enabled` | 布尔值，`true` | 启用世界引擎 |
| `vocechat_base_url` | 字符串，`http://[IP]:3000` | 各角色共用的 VoceChat 发信接口地址 |
| `danbooru_cache_path` | 字符串，`""` | Danbooru 只读缓存路径。留空读取 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`，相对路径以 AstrBot 数据根为基准 |
| `auto_start_heartbeat` | 布尔值，`true` | 启动后自动开启世界心跳 |
| `max_upload_size_mb` | 非负整数，`50` | 控制台上传图片的解码后上限，单位 MiB，`0` 表示插件端不限大小 |
| `map_version` | 字符串，`V1.0` | 可选 `V1.0` 或 `V2.0`。切换时只需修改这一项，保存并重载插件 |

在控制台「设置中心 → 模型用途路由 → 模型单步超时（秒）」可调整 `llm_timeout_seconds`。默认 120 秒，接受 15～600 的整数，含格式修复重试。保存后下一次模型调用采用新值。导演推演与序幕另有 180 秒的整轮时限。

容器部署时，确认 VoceChat 可访问 AstrBot 收信 Webhook，AstrBot 可访问 VoceChat 发信 API。反向代理需为图片上传的 Base64 和 JSON 封装预留空间。 [脱敏部署交接模板](./docs/SERVER_HANDOFF.example.md)

## 信标地图、旅行与版本更新

- **随插件交付的版本地图**。当前两版各有 12 个分区、321 个信标和 411 条显式边。路由为跨 `unit` 生成 1,166 对中枢双向互传连接，单次路线最多使用一次中枢互传；同 `unit` 路线优先只走非中枢边，若陆路网络断开且允许互传，再以单次同区中枢直传连接孤立子区；不会借道外区中枢折返。并支持数据中声明的同分区换层。待核边默认按双向通行，可用 `RouteOptions(include_unverified=False)` 排除。地图资源随插件源码和 wheel 交付，`maps/manifest.json` 索引各版本目录，共享瓦片、地名和投影数据位于 `maps/shared/`。控制台提供主地图、独立面板、楼层与反重力图层、信标搜索和路线预览。
- **玩家移动采用方案 B**。确认后按最短可通行路线一次抵达，按路线耗时推进世界时钟，并在同一事务写入位置和 `journeys` 行程。再次选择当前位置时耗时为零，无新行程。`TravelPolicy` 和带出发、预计到达、实际到达及状态的 `Journey` 为方案 C 的分时到达预留接口。
- **世界线重启和增量同步**。首次启动在 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/` 初始化 SQLite，播种所选地图并导入 9 份首发包。首次升级遇到旧拓扑存档时，启动事务会清空旧世界数据及快照并按信标地图重建。后续同体系 `beacon_v3` 版本通过 `MapSeedAdapter` 投影并由 `sync_map_catalog_to_db` 增量同步，保留剧情及历史行程，为失效的玩家位置、家园和角色位置选择安全锚点。
- **新增版本**。把新版本目录（如 `V3.0`）放在地图源根目录，与需要继续提供的版本及共享「拼接定稿」目录一同导出。以下命令会重建整个 `maps/` 输出目录。

  ```sh
  python tools/export_map.py --source <map_dir> --output maps
  ```

  按需将新版本加入 `_conf_schema.json` 的 `map_version.options`，随插件交付新的 `maps/`。选定该版本后保存并重载插件。

## 核心特点

- **微内核 + 可插拔卡带架构**：`kernel/` 提供开放数据模型、六类注册插槽（模组、Prompt 拦截器、通道、媒体、采集源、前端面板）和独立的异步事件总线（12 个强类型事件）、脱敏滚动日志、安全本地素材托管与控制台服务层。Prompt 改写走拦截链，`chat.before_llm` 只发通知，不广播私密记忆；卡带互不导入，坚持「角色 = 数据」。
- **首发 9 份纯 JSON 世界包**：1 份玩家、6 名角色（调月莉音与今州五女）、1 份序幕暗线、1 份初始关系。`world_packs/relations.json` 采用 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`，包含 `rio → player`、`jinhsi ↔ changli/sanhua`、`yangyang ↔ jinhsi/sanhua/changli`、`sanhua → rio`（察觉异界微弱异常频率）、`yinlin → jinhsi/changli`。首次导入在事务中写入，重导用 `INSERT OR IGNORE`，不覆盖已有动态关系；内容支持字段级人工锁与自动编译。
- **SQLite 方案 A 与安全读档**：标准库 `sqlite3` + `asyncio.Lock` + `asyncio.to_thread`，零外部数据库驱动；`isolation_level=None` 下显式执行 `BEGIN IMMEDIATE / COMMIT / ROLLBACK`，迁移用 `sqlite3.complete_statement` 拆句，禁用 `executescript()`。快照以 `zlib` 压缩业务状态到 `payload_blob`，记录格式版本，不带冗余调试 Trace；目标缺失返回 `404`，有效目标先建保护性备份再恢复。`proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`player_profile` 保留，严禁对回滚表建立 `FOREIGN KEY`。
- **多角色运行边界**：推演在单事务内落盘事件、角色和关系；私聊仅注入该角色可见的记忆。会话绑定同时校验同角色数组内重复与跨角色启用绑定占用（`409 SESSION_BINDING_CONFLICT`，停用不占跨角色名额），同次主动图文锁定同一目标。现实墙钟与游戏世界日分工，支持低功耗巡航、推演超时熔断及幂等停机；演练只读，不落盘、不外发。
- **《鸣潮》盘古终端风格可插拔控制台**：内置 AstrBot 原生 WebUI 面板，支持浅色/深色双主题自动同步、大区动态氛围色、多级瓦片信标地图（支持楼层、独立面板、路线预览和世界时间结算）、暗线进度与待办管理、日常纯净模式与开发者调试模式（含实时日志与一键脱敏排障包）。

## 架构蓝图与模板（`docs/`）

- [01_ARCHITECTURE.md](./docs/arch/01_ARCHITECTURE.md) — 微内核与可插拔卡带总架构（含 VoceChat 收/发双地址图解与真机对接速查）
- [02_DATA_CONTRACT.md](./docs/arch/02_DATA_CONTRACT.md) — 开放式数据模型、12 事件强类型载荷、关系方向铁律、双时钟口径与安全读档规范（18 张核心／扩展表 + 1 张迁移表（`schema_migrations` 只保留、不回滚））
- [03_API_CONTRACT.md](./docs/arch/03_API_CONTRACT.md) — AstrBot v4 前后端真实接线规范、Bridge SDK 自包含示例与 6 张卡带接口协议
- [04_UI_SPEC.md](./docs/arch/04_UI_SPEC.md) — 《鸣潮》盘古终端风格前端设计规范（含防 XSS 安全红线与纯净/调试双态）
- [05_SESSION_PLAYBOOK.md](./docs/arch/05_SESSION_PLAYBOOK.md) — 四阶段开发顺序、全局协作准则与模块树总调度入口
- [模块任务树（docs/modules/）](./docs/modules/README.md) — 按 7 主模块 / 25 子模块拆分的树状实施提示词与 GitHub 分派入口
- [SERVER_HANDOFF.example.md](./docs/SERVER_HANDOFF.example.md) — 脱敏服务器部署交接模板（真实环境参数仅本地保管，严禁提交仓库）

## 开发进度

M1～M7（微内核、世界内容包、内容编译器、世界导演、对话/主动/视觉卡带、盘古终端控制台与 AstrBot 宿主接线）已实现并通过离线集成测试，真机环境待联调。 [M7 任务树](./docs/modules/07-assembly-and-deploy/README.md)
