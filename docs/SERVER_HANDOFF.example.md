# 服务器部署交接信息模板（脱敏示例 · 严禁填写真实密钥提交 Git）

> **用途**：本文件为公开仓库内自包含的**脱敏配置模板**，帮助开发会话理解目标部署环境的结构与核验项。  
> **安全铁律**：真实服务器公网 IP、域名、SSH 私钥路径、账号与 API 密钥仅保存在用户本地（例如被 `.gitignore` 屏蔽的 `SERVER_HANDOFF.md`），**严禁提交到公开 GitHub 仓库**！  
> **部署边界**：代码研发与自动化测试在本地完成；项目完成后可按用户本地提供的真实交接文档部署至目标主机进行实机测试，但**必须先汇报验收结果并征得仓库主人明确确认后再部署**。

---

## 一、目标主机基础信息（由用户本地填写）

| 配置项（中文） | 占位符 / 示例说明 |
|---|---|
| 主机公网 IP | `<YOUR_HOST_IP>` |
| 主机绑定域名（可选） | `<YOUR_DOMAIN>` |
| 操作系统 | Ubuntu 24.04 LTS（示例） |
| SSH 登录账号与私钥 | `<SSH_USER>@<YOUR_HOST_IP>`（私钥路径由本地单独保管） |
| 业务进程属主 | `<SERVICE_OWNER>:<SERVICE_GROUP>` |
| AstrBot 数据目录（`<ASTRBOT_DATA_DIR>`） | 由插件根据自身目录自动推导（`../../plugin_data/astrbot_plugin_solaris_world`），无需写死 |

---

## 二、服务与端口拓扑结构（Docker + AstrBot 典型本机隔离模型）

> 内部业务服务均仅监听本机回环或 Docker 内网网桥，不直接向公网暴露内部端口。

| 服务 | 典型监听地址（示例） | 用途说明 |
|---|---|---|
| **反向代理（nginx）** | `[IP]:80` / `[IP]:443` | 对外 HTTPS 入口。按控制台图片上传上限设置 `client_max_body_size`，默认可用 `70m` |
| **VoceChat 服务**（`0.5.41`） | `127.0.0.1:3000` | **发消息 API 出口**：本插件无状态通道适配器共享此连接池，按角色 `ChannelBinding` 传参发消息与三步传图 |
| **AstrBot 主程序**（`4.30.0-beta.2`） | WebUI `127.0.0.1:6185` | AstrBot 后台管理页与内置插件控制台（`PluginPageService`） |
| **VoceChat 聊天适配器**（`astrbot_plugin_vocechat_v2 v1.0.1`） | 主 Bot `<DOCKER_BRIDGE_IP>:8080`<br>独立角色 Bot `<DOCKER_BRIDGE_IP>:8081` | **收消息 Webhook 入口**：每个 VoceChat Bot 对应 AstrBot 中一个独立平台实例与监听端口，互不串号 |

---

## 三、地图与上传部署核验

- 随插件部署完整的 `maps/`，包括 `manifest.json`、各版本目录和 `shared/`。在 AstrBot 插件配置页修改 `map_version` 后保存并重载，默认 `V1.0`，还可选择 `V2.0`。在地图面板核对版本、瓦片加载与路线预览。
- `max_upload_size_mb` 默认 `50`，单位 MiB，`0` 表示插件端不限大小。正数配置时，设解码后字节上限为 `N = max_upload_size_mb × 1024²`，插件 HTTP 请求体上限为 `4 × ceil(N / 3) + 64 × 1024` 字节。默认约需 66.73 MiB 的请求体空间。调整后核对反向代理的独立限制。
- 升级旧拓扑时会清空旧存档与快照并重建。部署前备份现有插件数据目录，启动配置清单见仓库首页。 [根 README](../README.md#启动配置)

## 四、协同插件与真机对接检查清单

上线前逐项核对：

1. **Danbooru 角色标签查询助手**（`astrbot_plugin_danbooru_lookup`）：
   - 缓存文件默认按相对路径推导：`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`（支持在 `_conf_schema.json` 通过 `danbooru_cache_path` 覆盖）；
   - **铁律**：仅只读检索，严禁写回修改。
2. **NAI 生图插件**（`astrbot_plugin_nai_image`）：
   - 通过 `context.get_all_stars()` 查找已启用的插件实例，调用 `await nai_plugin._generate_one(..., apply_outfit=False)`；失败记日志并优雅降级纯文字。
3. **长期记忆插件**（`astrbot_plugin_livingmemory`）：
   - 与本插件分工互补；`persona_mode="takeover"`（全权接管人设）采用前置注入角色人设并保留其他插件追加记忆区块，避免覆盖长期记忆。
4. **独立 Bot 账号创建边界**：
   - 经用户确认进入目标主机部署与实机测试阶段后，**允许代建 VoceChat 独立角色 Bot 账号**（如调月莉音独立 Bot），并在 AstrBot 与「索拉里斯控制台 → 设置中心」完成独立端口与通道绑定配置（密钥严禁泄露到仓库或日志）。
5. **UTF-8 BOM 注意**：
   - 如目标主机上存在带 UTF-8 BOM 的 AstrBot 配置文件，任何读取脚本均应使用 `encoding="utf-8-sig"`。
