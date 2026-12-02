# M7.2 · 宿主钩子、全链路验收与部署

## 1. 元信息

| 项目 | 内容 |
|---|---|
| 所属 / 层级 / 阶段 | [M7](../README.md) · Layer 3 AstrBot 薄壳 · 阶段 4 |
| 前置验收 | M1～M6 全部通过；在 M7.1 之后实施 |
| 交付目标 | 心跳、会话与协同插件接线、离线端到端验收、确认后实机测试 |

## 2. 引用材料与路径清单

- 读 [AGENTS.md](../../../../AGENTS.md)、[公共协作准则](../../README.md#全局公共协作准则)、[口径备忘](../../README.md#已对齐的-5-处蓝图小口径备忘) 和 [M7 总览](../README.md)。M1～M6 全部验收通过；[M7.1](../01-plugin-shell-and-api/README.md) 已交接装配、配置和 HTTP 接线。
- 读 [总架构 §六](../../../arch/01_ARCHITECTURE.md#六目标主机主机-a真机接口适配速查表已实查验证) 的真实宿主签名、[数据契约](../../../arch/02_DATA_CONTRACT.md) 的双时钟和事件载荷、[API 契约](../../../arch/03_API_CONTRACT.md) 的 `bootstrap` 返回字段，以及 [脱敏交接模板](../../../SERVER_HANDOFF.example.md)；未确认部署前不读取真实交接文档。
- 核对 [M2 双时钟与天气](../../02-kernel-runtime/01-clock-and-weather/README.md)、[M4 导演生命周期](../../04-world-director/02-lifecycle-and-routes/README.md) 和 [M5 对话、主动联系与生图](../../05-interaction-and-media/README.md) 的宿主接线入口。

| 交付物 | 从本页出发 | 仓库根路径 |
|---|---|---|
| 会话、心跳、对话及生图接线 | `../../../../main.py` | `main.py` |
| 集成验收覆盖标识 | `../../../../tests/test_m7_integration.py` | `tests/test_m7_integration.py` |

按 `01 → 02` 串行交接，或在同一 PR 内按序实施，禁止并发修改同一 `main.py`。蓝图中的测试路径只标识覆盖范围，不表示默认新建；默认运行已有测试，补以只读检查、本地临时验证或手工验收，只有用户明确要求时才新增仓库测试文件。不得以占位测试凑数，也不得参与其他模块的并发写入。

## 3. 实施提示词

```text
接续 M7.1，按真实 AstrBot 接口在薄壳中接线，不重新实现业务。落实现实墙钟心跳、防抖完整问答、先注入再广播、`assistant` 写回与 NAI 复用；关键接线写详细注释。以离线验证覆盖清单记录证据，峰值内存保持低于 90%，不默认新增仓库测试文件。完成后先汇报并停下；独立 Bot 代建只限用户确认后的部署阶段，不接触私钥权限，GitHub 推送另外审阅确认。
```

## 4. 详细功能规格与防踩坑红线

1. **现实墙钟心跳**：插件及 `auto_start_heartbeat` 启用时启动定时协程。启动先调用 `clock` 做停机防追赶风暴平滑对齐，至多补跑一次推演，禁止循环追赶；`tick_interval_minutes` 按现实墙钟（`+08:00`）计，不随游戏倍速改变。跨多个游戏日仍仅走一次合并日结链路，业务交给导演卡带。插件停止时取消心跳与尚未触发的闲置任务。
2. **已有会话与模型请求钩子**：汇总 AstrBot 发现的会话到 `bootstrap.available_sessions`，供控制台下拉点选。`on_llm_request` 只匹配启用中的 `bound_session_umo`，不影响原主 Bot、QQ 或未绑定会话。**先由 `main.py` 调用 `mod_chat_bridge` 组装人设/状态卡与隔离记忆并注入当前 `req.system_prompt`，再由薄壳发布一次强类型 `chat.before_llm`**（`character_id`、`session_umo`、`persona_mode`、`is_face_to_face`、`character_memory_digest` 五项必填，按需附 `location_id`、`trace_id`）。`takeover` 前置人设并保留 `livingmemory` 等追加区块，`append` 保留原人设；事件订阅不再二次注入。由 `mod_proactive` 订阅同一事件，仅清零该角色未回复计数。
3. **闲置防抖反哺**：为匹配的绑定会话分别计时，默认 `chat_idle_summary_minutes=10`（现实分钟，可热改），用户有新消息即重置。到点从 `ConversationManager` 读取该会话最近完整多轮问答（含玩家与角色回复），复核绑定仍有效，再按数据契约发布 `chat.idle_summary`，包含 `character_id`、`session_umo`、`messages`、`trace_id`，可补 `idle_minutes`；由对话卡带提取待办、情绪和关系变化，不在薄壳结算。
4. **写回对话与生图接线**：用 `get_curr_conversation_id(umo)` 取得会话，不存在先 `new_conversation(umo)`；主动文字和发图情境锚点必须以 `assistant` 身份通过 `conversation_store` 或按总架构用 `add_message_pair` 写回正确会话。**绝不调用 `append_message()`**，它会把角色发言写成 `user`。用 `context.get_all_stars()` 定位已启用的 `astrbot_plugin_nai_image`（NAI 生图插件），通过注入回调复用 `await nai_plugin._generate_one(prompt=..., style=..., size=..., apply_outfit=False)`；先文字后触发配图、发送成功后才写锚点。找不到插件或生成失败时记脱敏日志，降级纯文字。
5. **本地验收后再部署**：按下一节跑完并用通俗中文汇报结果、变更文件、测试证据、内存峰值和未验项目，然后停下等用户明确确认。获准后，按用户本地提供的真实交接文档部署主机 A，重启服务并核对日志无报错、控制台能正常打开；在确认范围内可代建调月莉音等角色的独立 VoceChat Bot、配置独立收信端口与通道绑定。严禁修改用户本地私钥原文件权限；真实 IP、域名、账号、私钥路径、密钥等仅本地保管，不入库、不进日志。**GitHub 推送是独立审批，提交给用户审阅确认后才可推送。**

## 5. 验收清单

- [ ] 六张卡带的 `web_routes()` 全量自动挂载；从 HTTP 层验证 200 成功、400 坏入参、403 调试门禁、404 缺失、409 绑定或重入冲突，不只断言 JSON 错误字段。
- [ ] 多主角色并发收发零串号、隔离会话与私密记忆；`chat.before_llm` 在注入后发布且仅清零当前角色未回复记录；默认 10 分钟防抖取得完整多轮，能从序幕推进到对话反哺并验证待办/关系原子落盘。
- [ ] `assistant` 写回角色正确；先文字后触发 NAI 配图，发图成功写入情境锚点；生图失败与演练模式均不误发。
- [ ] 双时钟、停机防风暴、跨日合并及原子状态写入；按 16 表归属读档且保留 `schema_migrations`，自动快照滚动保留 14 份、手动快照不被清理。
- [ ] 日志与排障导出全链路脱敏；素材上传核对 Base64 解码后 ≤5 MB、文件头魔数（Magic Bytes）和防路径穿越；验证 Wiki URL 防服务端请求伪造（SSRF）保护。
- [ ] 汇总 M1～M7 全量单元测试与端到端覆盖记录；按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m7_integration.py` 入库由用户明确确认。验收目标是实际运行的必需验证全部通过；缺项如实列为未验，不得标 100% 通过。
- [ ] 用户确认后再重启主机 A 服务、查日志、打开控制台。若在批准范围内代建 Bot，再用实际私聊验证独立收信端口与绑定；既有 Bot 和 QQ 不受影响。未获得确认则记录「未部署」。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M7`；标签 `module:m7`、`submodule:host-hooks-and-deploy`、`phase:4`。承接 M7.1，说明全量测试结果和未验事项，PR 不附真实交接资料、敏感日志或内部审阅文本。按[公共协作准则](../../README.md#全局公共协作准则)执行审阅、推送和部署门禁。
