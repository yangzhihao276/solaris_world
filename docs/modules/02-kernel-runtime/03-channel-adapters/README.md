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
实现无状态抽象和共享发信连接池，构造器支持覆盖 base_url；发文、传图、探测/握手显式传调用方选定的绑定，提供幂等 close() 且只关闭自有会话。严格按 VoceChat 0.5.41 三步传图，无角色凭据滞留，日志/错误全脱敏。详细中文注释解释按次鉴权和收发端口；用 Mock 验证并发和各请求段。
```

## 4. 详细功能规格与防踩坑红线

- 落实 `ChannelAdapter`：`send_text(binding,text)`、`send_image(binding,image_bytes,filename,caption="")`、`health_check(binding)`、`send_test_handshake(binding)` 均显式接收 `ChannelBinding`，并提供 `async def close(self) -> None`。`vocechat_dm` 按类型注册一个共享适配器，复用 `aiohttp.ClientSession`；不得在 `self`、共享默认头或全局状态缓存角色 `api_key`、`target_id` 或 Bot 身份。每次调用从所传绑定取值，热改密钥下次调用生效，并发不串号。错误与日志均脱敏。
- **会话所有权**：`close()` 幂等，仅关闭适配器拥有的共享 `ClientSession`；借用的会话由其拥有者关闭，不能误关宿主/其他插件资源。启动半途失败、重复停机以及会话尚未创建时都能安全清理；M7 停止新任务、取消并等候在途任务后调用关闭，不在关闭后重新创建连接池。
- **目标继续透传，不由适配器二选**：发送端调用方优先用显式零基 `target_binding_index`；无显式索引时优先启用且具备所需发送能力、目标配置完整的 `is_primary=True`，否则按原数组选首个符合这些条件的绑定。`is_primary` 默认 `False`，每角色最多一个启用主绑定。显式目标无效时跳过并记原因，不回退。主动分段、配图和回写用同一锁定目标；`world.media.requested` 透传索引及 `target_binding_ref`（仅 `channel_type/bot_uid/target_id/bound_session_umo`，不含 `api_key`），配图发送前复核索引和引用仍匹配再用当前密钥；绑定失效不改投。两项均缺省只用于独立媒体请求，由调用方选择一次目的地。
- 发信 `base_url` 默认 `http://127.0.0.1:3000`，构造参数允许覆盖（M7 映射 `vocechat_base_url`）。**收发分开**：发信由本插件到 VoceChat `/api/bot/...`，所有角色共用发信池；入站是 VoceChat 容器向各 AstrBot 平台实例的 webhook，每 Bot 独立端口（例：8080/8081），不拿 webhook 地址作发送地址，不在本模块承担收信或对话写回。
- VoceChat **0.5.41** 本地图严格三步，所有请求使用同一次调用的绑定：
  1. `POST /api/bot/file/prepare`，JSON `{content_type, filename}` 获取 `file_id`。
  2. `POST /api/bot/file/upload`，`multipart/form-data` 字段 `file_id`、`chunk_data`、`chunk_is_last="true"`，获取上传返回路径。
  3. `POST /api/bot/send_to_user/{uid}`，`uid` 来自该次绑定的 `target_id`；头 `Content-Type: vocechat/file`，请求体为上传返回的路径 JSON。前一步失败则不继续，以失败结果返回调用方，不冒报投递成功。
- 通道探测由控制台按原始数组零基 `binding_index` 选最新启用绑定；省略时优先启用主绑定，否则取首个启用绑定；无可用项、显式越界或停用均为 `400 INVALID_BINDING_INDEX`。`health_check` 默认不发消息；只有显式 `send_handshake=true` 才调用 `send_test_handshake`。连接、鉴权或握手失败由控制台回 HTTP 200 `{ok:false, latency_ms, detail_zh}`，未发请求耗时为 0；中文诊断不带密钥。配额、勿扰、跳过记录、演练和对话回写属 M5/M7。

## 5. 完成定义与验收标准（DoD）

- [ ] Mock 多 Bot 并发文本、图片与探测，共用 HTTP 池而请求鉴权与收件人隔离；热改密钥下次生效，默认/覆盖发信地址不误用入站端口。验证 `close()`、重复停机、部分初始化及自有/借用会话，只关闭自有连接池一次。
- [ ] 断言三步传图的顺序、字段、multipart、最后一段标记、最终 `Content-Type` 和目标路径 JSON；模拟中途失败，后续不发送且日志脱敏。
- [ ] 以调用方替身验证显式索引优先、启用合格主绑定/首个合格绑定、显式无效不改投；分段、配图、回写同目标，透传不含密钥，索引或目标变化时跳过。
- [ ] 验证探测最新绑定、探测主绑定与下标默认规则、可选握手、400 输入拒绝、HTTP 200 失败 DTO；关闭调试或未显式开启握手时不主动发信。仅用离线 Mock，不接触真实 Bot/凭据。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

先合 M1 契约与 Registry；本 PR 可与 M2.1/M2.2 独立合并，之后由 M5 消费、M7 接线。推送前交用户审阅确认，PR 仅放脱敏 Mock 实证与依赖顺序，不放内部审阅文本、真实账号或地址。
