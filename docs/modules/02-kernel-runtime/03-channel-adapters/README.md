# M2.3 · 无状态通道与 VoceChat 私聊适配

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M2.3 · [M2 微内核运行时](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 通道契约](../../01-kernel-core/01-models-and-contracts/README.md)、[M1.2 注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[M1.3 日志](../../01-kernel-core/03-logger/README.md) |
| 并行属性 | M1 验收后，无 M2 内部前置；通道基类和私聊实现同一 PR |
| 建议 GitHub Issue / Labels / 分支 | `M2.3 实现无状态 VoceChat 通道和三步传图` / `module:m2`、`area:channels` / `feat/m2-vocechat-channel` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第三、四、六节：共享通道插槽、收发地址和三步传图。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第一节、第二节 §3、第五节 §2～3：启动地址、绑定、无状态 Protocol 与脱敏；[API 契约](../../../arch/03_API_CONTRACT.md)第一节、第二节 §3：调试测试。
- [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则；[M1.5 控制台](../../01-kernel-core/05-console-service/README.md)、[M5 主动联系](../../05-interaction-and-media/02-proactive-messenger/README.md)、[M5 视觉媒体](../../05-interaction-and-media/03-visual-nai/README.md)是消费方。实机配置另见 [M7 宿主接入](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md)及[脱敏交接模板](../../../SERVER_HANDOFF.example.md)，本阶段只离线验证。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| `ChannelBinding`、`ChannelAdapter` | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 通道注册与日志 | `../../../../kernel/registry.py`、`../../../../kernel/logger.py` | `kernel/registry.py`、`kernel/logger.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 通道基类 | `../../../../kernel/channels/base.py` | `kernel/channels/base.py` |
| VoceChat 私聊 | `../../../../kernel/channels/vocechat_dm.py` | `kernel/channels/vocechat_dm.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m2_infra.py` | `tests/test_m2_infra.py` |

## 3. 实施提示词

```text
按 AGENTS.md 实施 M2.3，重点读 docs/arch/01 第六节、02 绑定/Protocol、03 调试通道及 05 的 M2。只写 kernel/channels/base.py、kernel/channels/vocechat_dm.py；共享回归需用户批准并指定负责人。禁止改卡带、宿主接线、反代或真实账号。
实现无状态抽象和共享发信连接池，构造器支持覆盖 base_url；每次发文、传图、探测/握手显式传最新绑定。严格按 VoceChat 0.5.41 三步传图，无角色凭据滞留，日志/错误全脱敏。详细中文注释解释按次鉴权和收发端口；用 Mock 验证并发和各请求段。
```

## 4. 详细功能规格与防踩坑红线

- 落实 `ChannelAdapter`：`send_text(binding,text)`、`send_image(binding,image_bytes,filename,caption="")`、`health_check(binding)`、`send_test_handshake(binding)` 都显式取当前 `ChannelBinding`。`vocechat_dm` 按类型注册 1 个共享适配器/发信连接池；可复用 HTTP 会话，**不得**在 `self`、共享默认头或其他全局状态缓存某角色的 `api_key`、`target_id` 或 Bot 身份；凭据按请求传入，热改 Key 下一次调用立即生效，多角色并发不得串号。错误与日志均脱敏。
- 发信 `base_url` 默认 `http://127.0.0.1:3000`，构造参数允许覆盖（M7 映射 `vocechat_base_url`）。**收发分开**：发信由本插件到 VoceChat `/api/bot/...`，所有角色共用发信池；入站是 VoceChat 容器向各 AstrBot 平台实例的 webhook，每 Bot 独立端口（例：8080/8081），不拿 webhook 地址作发送地址，不在本模块承担收信或对话写回。
- VoceChat **0.5.41** 本地图严格三步，所有请求使用同一次调用的绑定：
  1. `POST /api/bot/file/prepare`，JSON `{content_type, filename}` 获取 `file_id`。
  2. `POST /api/bot/file/upload`，`multipart/form-data` 字段 `file_id`、`chunk_data`、`chunk_is_last="true"`，获取上传返回路径。
  3. `POST /api/bot/send_to_user/{uid}`，`uid` 来自该次绑定的 `target_id`；头 `Content-Type: vocechat/file`，请求体为上传返回的路径 JSON。前一步失败则不继续，以失败结果返回调用方，不冒报投递成功。
- 通道探测用最新角色绑定，`health_check` 默认不发消息；只有调试接口显式 `send_handshake=True` 才调用 `send_test_handshake`。控制台聚合返回 `ok/latency_ms/detail_zh`；使用中文诊断且不带原密钥。配额/勿扰、跳过记录、演练和助手上下文写回属 M5/M7，不由适配器自行决定。

## 5. 完成定义与验收标准（DoD）

- [ ] Mock 不同 Bot/目标的并发文字、图片和探测，断言共享 HTTP 池且鉴权、目标正确；热改 Key 立即生效，不残留旧 key；测试默认地址及覆盖地址，不误用入站端口。
- [ ] 断言三步请求顺序、路径、字段、multipart、最后一段标记、最终 `Content-Type`、目标与路径 JSON；模拟中途错误，后续不发送，日志不泄露凭据。
- [ ] 分别验证通道探测、可选握手、失败与诊断字段；调试关闭或未显式开启握手时不主动发信。离线用 Mock，不接触真实 Bot/凭据。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

先合 M1 契约与 Registry；本 PR 可与 M2.1/M2.2 独立合并，之后由 M5 消费、M7 接线。推送前交用户审阅确认，PR 仅放脱敏 Mock 实证与依赖顺序，不放内部审阅文本、真实账号或地址。
