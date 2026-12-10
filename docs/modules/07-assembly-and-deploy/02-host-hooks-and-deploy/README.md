# M7.2 · 宿主钩子、全链路验收与部署

## 1. 元信息

| 项目 | 内容 |
|---|---|
| 所属 / 层级 / 阶段 | [M7](../README.md) · Layer 3 AstrBot 薄壳 · 阶段 4 |
| 前置验收 | M1～M6 全部通过；在 M7.1 之后实施 |
| 交付目标 | 心跳、会话与协同插件接线、离线端到端验收、确认后实机测试 |

## 2. 引用材料与路径清单

- 读 [AGENTS.md](../../../../AGENTS.md)、[公共协作准则](../../README.md#全局公共协作准则)、[契约同步速查](../../README.md#架构契约同步速查) 和 [M7 总览](../README.md)。M1～M6 全部验收通过；[M7.1](../01-plugin-shell-and-api/README.md) 已交接装配、配置和 HTTP 接线。
- 读 [总架构 §六](../../../arch/01_ARCHITECTURE.md#六目标主机主机-a真机接口适配速查表已实查验证) 的真实宿主签名、[数据契约](../../../arch/02_DATA_CONTRACT.md) 的双时钟和事件载荷、[API 契约](../../../arch/03_API_CONTRACT.md) 的 `bootstrap` 返回字段，以及 [脱敏交接模板](../../../SERVER_HANDOFF.example.md)；未确认部署前不读取真实交接文档。
- 核对 [M2 双时钟与天气](../../02-kernel-runtime/01-clock-and-weather/README.md)、[M4 导演生命周期](../../04-world-director/02-lifecycle-and-routes/README.md) 和 [M5 对话、主动联系与生图](../../05-interaction-and-media/README.md) 的宿主接线入口。

| 交付物 | 从本页出发 | 仓库根路径 |
|---|---|---|
| 会话、心跳、对话及生图接线 | `../../../../main.py` | `main.py` |
| 集成验收覆盖标识 | `../../../../tests/test_m7_integration.py` | `tests/test_m7_integration.py` |

按 `01 → 02` 串行交接，或在同一 PR 内按序实施，禁止并发修改同一 `main.py`。蓝图中的测试路径只标识覆盖范围，不表示默认新建；默认运行已有测试，补以只读检查、本地临时验证或手工验收，只有用户明确要求时才新增仓库测试文件。不得以占位测试凑数，也不得参与其他模块的并发写入。

## 3. 实施提示词

```text
接续 M7.1，按真实 AstrBot 接口在薄壳中接线，不重新实现业务。落实现实墙钟心跳、防抖与增量反哺、先执行 Registry 拦截链再发纯通知、`add_message_pair` 成对回写及 NAI 复用；关键接线写详细注释。以离线验证覆盖清单记录证据，峰值内存保持低于 90%，不默认新增仓库测试文件。完成后先汇报并停下；独立 Bot 代建只限用户确认后的部署阶段，不接触私钥权限，GitHub 推送另外审阅确认。
```

## 4. 详细功能规格与防踩坑红线

1. **现实墙钟心跳**：插件及 `auto_start_heartbeat` 启用时启动定时协程。启动先调用 `clock` 做停机防追赶风暴平滑对齐，至多补跑一次推演，禁止循环追赶；`tick_interval_minutes` 按现实墙钟（`+08:00`）计，不随游戏倍速改变。跨多个游戏日仍仅走一次合并日结链路，业务交给导演卡带。按低功耗配置及运行状态使用有效间隔，显式玩家活动恢复原频率，不覆盖暂停。所有心跳与挂起闲置任务交给 M7.1 的 `terminate()` 跟踪，停机后拒绝新任务并取消、限时等待。
2. **已有会话与模型请求钩子**：汇总会话到 `bootstrap.available_sessions`（`session_umo/channel_type/label/bound_character_id`），按 `(channel_type, session_umo)` 判断占用，未占用为 `null`。`on_llm_request` 只匹配启用绑定，不影响既有 Bot、QQ 或未绑定会话。构造 `PromptInterceptContext`，调用 Registry `get_prompt_interceptors()` 的快照，按 `priority` 降序、同优先级按注册顺序 `await intercept_system_prompt(ctx, system_prompt)`，逐次将返回值写入 `req.system_prompt`。单个拦截器异常记带 Trace 的脱敏 `ERROR`（不记录 Prompt 或私密记忆），保留上一阶段文本并继续。薄壳不直接导入对话卡带或组装记忆；`takeover` 首尾声明并保留原 Prompt 与 `livingmemory` 等区块，`append` 仅追加状态卡。
   - 链路完成后发布一次强类型纯通知 `chat.before_llm`：`character_id`、`session_umo`、`persona_mode`、`is_face_to_face` 必填，`location_id`、`trace_id` 可选，共六项元数据，不含宿主请求、Prompt 或私密记忆，也不依赖订阅者回填。`mod_proactive` 据此清零对应角色未回复计数并刷新 `last_player_activity_at_iso`、恢复基础心跳；主动卡带停用时薄壳经内核活跃更新入口兜底。
3. **闲置防抖反哺**：为匹配的绑定会话分别计时，默认 `chat_idle_summary_minutes=10`（现实分钟，可热改），用户有新消息即重置。到点复核绑定仍启用，从 `ConversationManager` 提交可校验原始消息边界的待检查问答，再发 `chat.idle_summary`（`character_id`、`session_umo`、`messages`、`trace_id`，可带 `idle_minutes`）；由对话卡带依持久水位筛选完整增量，过滤系统锚点对，提取待办、情绪和关系变化并原子落盘。薄壳不做业务结算、不预先推进水位。
4. **写回对话与生图接线**：先用本次锁定绑定的 `bound_session_umo` 调 `get_curr_conversation_id(umo)`，不存在则先 `new_conversation(umo)`；序幕、主动文字与配图统一 `add_message_pair`，`user` 写 `[系统情境：...]` 轻量锚点，`assistant` 写一条完整角色文本或图像说明。2～3 段文字按原序合并实际送达片段，部分失败记脱敏原因、按一次主动联系计量，全部失败不回写；图片仅真正送达后写入。不调用 `append_message()`，不单写角色消息。经 `context.get_all_stars()` 定位已启用 `astrbot_plugin_nai_image`，注入生成回调并由薄适配使用 `inspect.signature` 只传 `_generate_one` 支持的关键字参数；不兼容、缺失、`TypeError` 或运行失败记明确脱敏降级原因、保留纯文字。文字实际送达才请求配图，图文使用同一锁定绑定，失效不改投。
5. **本地验收后再部署**：按下一节跑完并用通俗中文汇报结果、变更文件、测试证据、内存峰值和未验项目，然后停下等用户明确确认。获准后，按用户本地提供的真实交接文档部署主机 A，重启服务并核对日志无报错、控制台能正常打开；在确认范围内可代建调月莉音等角色的独立 VoceChat Bot、配置独立收信端口与通道绑定。严禁修改用户本地私钥原文件权限；真实 IP、域名、账号、私钥路径、密钥等仅本地保管，不入库、不进日志。**GitHub 推送是独立审批，提交给用户审阅确认后才可推送。**

## 5. 验收清单

- [ ] 六张卡带的 `web_routes()` 全量自动挂载；从 HTTP 层验证 200 成功、400 坏入参、403 调试门禁、404 缺失、409 绑定或重入冲突与 500 脱敏兜底，不只断言 JSON 错误字段。
- [ ] 多主角色并发收发零串号、隔离会话与私密记忆；验证拦截器优先级、同优先级顺序、单项异常隔离及 `chat.before_llm` 在链路完成后发一次六字段通知；只清零当前角色，更新活跃与巡航，涵盖主动卡带停用时的兜底。默认 10 分钟防抖，增量问答、锚点过滤、失败不推进、重复通知与读档不重放；从序幕推进到待办/关系原子落盘。
- [ ] 序幕、主动接触和发图均验收 `add_message_pair`（`user` 锚点 + 一条 `assistant`），测试无会话创建、全成功/部分送达片段合并/全部失败不回写；文字实际到达后才触发同目标 NAI 图，绑定失效不改投，发图成功才回写。生图失败与演练不误发。
- [ ] 双时钟、停机防风暴、跨日合并及原子状态写入；按 16 张核心／扩展表 + 1 张迁移表（`schema_migrations` 只保留、不回滚）的归属清单读档，自动快照滚动保留 14 份、手动快照不被清理。
- [ ] 日志与排障导出全链路脱敏；素材上传核对 Base64 解码后 ≤5 MB、文件头魔数（Magic Bytes）和防路径穿越；验证 Wiki URL 防服务端请求伪造（SSRF）保护。
- [ ] 重跑 [M1 架构红线守护](../../README.md#m1-架构红线守护与-m7-回归) 并核对已启用 CI；回归 `terminate()` 的逆序、限时等待、部分启动失败、重复调用和无泄漏。汇总 M1～M7 全量单元测试与端到端覆盖记录；按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m7_integration.py` 入库由用户明确确认。验收目标是实际运行的必需验证全部通过；缺项如实列为未验，不得标 100% 通过。
- [ ] 用户确认后再重启主机 A 服务、查日志、打开控制台。若在批准范围内代建 Bot，再用实际私聊验证独立收信端口与绑定；既有 Bot 和 QQ 不受影响。未获得确认则记录「未部署」。
  - 实查主机 A 的 `astrbot/dashboard/plugin_page_bridge.js` 非 2xx Promise reject 对象结构（HTTP 状态与业务错误体的实际层级），用真实非 2xx 验证 `api.js`/`normalizeBridgeError` 保留可恢复的状态、业务码及中文提示；不可恢复则按契约回退。
  - 实查 `astrbot_plugin_livingmemory`（长期记忆插件）的 `on_llm_request` 钩子优先级和宿主实际执行顺序，确认本插件 `takeover` 与其顺序稳定，角色设定有效且历史事实仍保留。
  - 实测热重载和停用 `terminate()`，核对心跳与闲置协程无残留、通道及自有外部连接关闭，SQLite 与日志句柄释放；重复操作无泄漏，借用的宿主插件未被关闭。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M7`；标签 `module:m7`、`submodule:host-hooks-and-deploy`、`phase:4`。承接 M7.1，说明全量测试结果和未验事项，PR 不附真实交接资料、敏感日志或内部审阅文本。按[公共协作准则](../../README.md#全局公共协作准则)执行审阅、推送和部署门禁。
