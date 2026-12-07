# M7.1 · 插件薄壳与 Web API

## 1. 元信息

| 项目 | 内容 |
|---|---|
| 所属 / 层级 / 阶段 | [M7](../README.md) · Layer 3 AstrBot 薄壳 · 阶段 4 |
| 前置验收 | M1～M6 全部通过；先于 M7.2 实施 |
| 交付目标 | 插件名片、六项中文启动配置、首次装配、控制台接口与优雅卸载 |

## 2. 引用材料与路径清单

- 读 [AGENTS.md](../../../../AGENTS.md)、[公共协作准则](../../README.md#全局公共协作准则) 和 [M7 总览](../README.md)；M1～M6 全部验收通过后开工。
- 读 [总架构 §六](../../../arch/01_ARCHITECTURE.md#六目标主机主机-a真机接口适配速查表已实查验证)、[数据契约](../../../arch/02_DATA_CONTRACT.md)（六项启动配置、`enabled_modules`、`RouteSpec`、`world.booted`）、[API 契约](../../../arch/03_API_CONTRACT.md)（真实注册、主干和六张卡带路由）、[脱敏交接模板](../../../SERVER_HANDOFF.example.md)（收发地址与只读缓存）。
- 核对 [M1 控制台服务](../../01-kernel-core/05-console-service/README.md)、[M2 运行底座](../../02-kernel-runtime/README.md)、[M3 世界内容包卡带](../../03-world-content/01-world-packs-module/README.md) 和 [M6 前端外壳](../../06-world-console-ui/01-theme-and-shell/README.md) 的接口交付。

| 交付物 | 从本页出发 | 仓库根路径 |
|---|---|---|
| 插件元数据 | `../../../../metadata.yaml` | `metadata.yaml` |
| 启动配置 | `../../../../_conf_schema.json` | `_conf_schema.json` |
| 初始化与 Web API 薄壳 | `../../../../main.py` | `main.py` |
| 脱敏三步接入指南 | [根 README](../../../../README.md) | `README.md` |

上游成品仅供读取；如需改契约或实现，先向主线程反馈。与 [M7.2](../02-host-hooks-and-deploy/README.md) 共用 `main.py`，按 `01 → 02` 串行：完成并验收 01 后再交给 02 追加宿主钩子；同 PR 交付也须按序，禁止并发修改同一文件。

## 3. 实施提示词

```text
实施 M7.1：只修改路径表中的插件名片、启动配置、薄壳装配/API 和根 README 接入指南；不动上游业务实现，不提前实现 M7.2 宿主钩子。按契约对齐真实 HTTP 状态与 500 脱敏兜底、默认配置、跨平台路径和逆序优雅停机，关键接线与边界写详细注释。用现有验收手段核对配置、首次导入、全量路由及调试门禁，反馈结果与 02 的接续点。
```

## 4. 详细功能规格与防踩坑红线

1. **插件名片与启动配置**。插件标识为 `astrbot_plugin_solaris_world`，`views` 为对象列表，控制台的 `name` 为 `world_console`，`target` 为 `plugin_page`。六项启动配置如下。

   | 配置键 | 中文说明 | 类型及默认值 |
   |---|---|---|
   | `enabled` | 启用索拉里斯世界引擎 | 布尔，`true` |
   | `vocechat_base_url` | VoceChat 本机发信接口地址 | 字符串，`http://127.0.0.1:3000` |
   | `danbooru_cache_path` | Danbooru 标签库只读缓存路径 | 字符串，`""`；留空即自动推导 |
   | `auto_start_heartbeat` | 插件启动后自动开启世界心跳 | 布尔，`true` |
   | `max_upload_size_mb` | 上传图片解码后上限，单位 MiB，`0` 表示插件端不限大小 | 非负整数，`50` |
   | `map_version` | 地图版本，保存后重载插件 | 字符串，`V1.0`，另可选 `V2.0` |

2. **跨平台装配**：从插件自身文件位置定位 AstrBot 数据根，不依赖当前工作目录、不硬编码主机路径；用路径对象拼出 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world`，以及默认 Danbooru 缓存 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`。允许 `danbooru_cache_path` 覆盖，缓存绝不写回。按依赖装配 Logger、自动迁移的 Database、EventBus、Registry、AssetStore、ConsoleService、Clock、LLMRouter；无状态 VoceChat 私聊通道按 `channel_type="vocechat_dm"` 注册，共享本机发信连接池、不保存角色密钥。
3. **卡带与初始化**：薄壳经 Registry 按 `enabled_modules` 装配 `mod_world_packs`、`mod_director`、`mod_chat_bridge`、`mod_proactive`、`mod_visual_nai`、`mod_content_compiler`；`main.py` 零业务卡带直接 `import`，只用 Registry 与公开接口，卡带之间也不得直接 `import`。启动从随包交付的 `maps/` 校验选定目录，调用内容包卡带的 `sync_map_catalog_to_db`，首次启动时导入 `world_packs/`。地图故障通过 `map_status` 呈现。初始化与订阅就绪后发布 `world.booted`。
4. **Web API 统一适配**：挂载 `ConsoleService` 主干、快照、素材、地图及调试接口，并注册瓦片和叠加层的只读文件路由；遍历六张卡带的 `web_routes()`，把每个 `RouteSpec` 挂载到 `/astrbot_plugin_solaris_world/console/mod/{route_namespace}/{spec.path}`，命名空间去掉 `mod_`，子路径不带前导 `/`。使用 `context.register_web_api(full_path, handler, [spec.method], spec.description)`，请求方法必须是列表。无参异步 handler 从 `astrbot.api.web.request` 读取 GET `request.args` 或 POST `await request.json(default={})`，按契约传 `params` 与 `body`。`console/debug/*`、`require_debug=True` 和混合接口的特权参数共用 `403 DEBUG_MODE_REQUIRED`，副作用前拦截；已知停用卡带返回 `409 MODULE_DISABLED`，不执行、不排队。用 `JSONResponse` 保留真实状态码：成功为 `status/data/server_time_iso`，业务错误为 `status/code/message`。所有响应递归脱敏，诊断详情不回真实密钥。
   - **P0-5 兜底**：注册的全部 API 在薄壳边界捕获未被处理的异常，记录可关联的脱敏结构化日志，统一返回 HTTP `500` 与固定 `{"status":"error","code":"INTERNAL_ERROR","message":"服务内部异常，请查看调试日志"}`。即使在调试态，响应也不含堆栈、密钥、原始请求或上游报文。
5. **`terminate()` 优雅停机**：① 置停机标志、拒绝新任务；② 取消心跳与挂起闲置任务并限时等待（如 5 秒）；③ 按装配逆序 `await mod.teardown()`，撤销注册、订阅，释放卡带自有资源；④ `await` 关闭所有通道适配器和本插件持有的外部 `aiohttp.ClientSession`，不关闭借用的宿主插件；⑤ 关 SQLite，再刷新并关闭日志句柄。每阶段以 `try/finally` 或等效机制确保后续清理继续，单项失败记脱敏 `ERROR`。启动半途失败走同一路径、部分初始化的资源也纳入清理，并支持重复调用不重复释放。M7.2 使用此协议登记并回收实际任务。
6. **根 README 三步接入**：用萌新能懂的话写清：（1）在 VoceChat（聊天服务）为角色创建独立 Bot，密钥只留本地；（2）在 AstrBot 的 VoceChat 聊天适配器中建独立平台实例，用单独端口接收 Webhook，先发一条私聊让 AstrBot 识别会话，说明它和所有角色共用的本机发信地址是两件事；（3）在「索拉里斯控制台 → 设置中心」选已有会话，确认角色绑定与「全权接管人设／仅追加状态卡」，再测试连通。公开示例只用脱敏值，不写入真实 IP、域名、服务器账号或密钥。

## 5. 验收清单

- [ ] 插件元数据能描述 `world_console`，启动配置包含六项，键名、类型、中文说明及默认值一致。
- [ ] 切换工作目录后路径推导不变；配置可覆盖只读缓存路径；首次导入与普通重启互不混淆。
- [ ] 全启用时六张卡带各自声明路由全部挂载，微内核主干/素材/调试接口无遗漏；开关控制符合契约，无双 `/console`、无 `mod_` 前缀串入。
- [ ] 分别核对成功、坏入参、调试禁用、资源不存在、绑定冲突、卡带停用及未捕获异常的真实状态码与 JSON 包裹；分别注入主干、调试与卡带异常，验证固定 `500 INTERNAL_ERROR` 及脱敏日志，即使调试开启也不回堆栈。
- [ ] 模拟正在运行、半启动失败及二次卸载，验证停机顺序、限时等待与单项异常不阻塞后续清理；无任务、连接、SQLite 或日志句柄残留。
- [ ] 在完整总装树衔接 [M1 AST 守护和 CI 门禁](../../README.md#m1-架构红线守护与-m7-回归)：检查卡带零互相导入、生产代码零首发角色 ID/主机绝对路径硬编码、`EventNames` 与 `PAYLOAD_MODELS` 精确映射 12 事件，另核对薄壳零业务卡带直接导入。守护获准落地后运行 `python -m pytest -q tests/test_architecture_guardrails.py`；获准启用的 CI 必须为绿，未启用只列离线证据。
- [ ] 三步指南能区分收信与发信，公开内容无真实主机信息；交接 `main.py` 的宿主扩展点给 02。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M7`；标签 `module:m7`、`submodule:plugin-shell-and-api`、`phase:4`。列清装配、API 与指南的实际变更及验证结果；该 PR 先于 M7.2 合并，同 PR 则先完成本任务再接续宿主钩子。按[公共协作准则](../../README.md#全局公共协作准则)执行审阅和推送门禁。
