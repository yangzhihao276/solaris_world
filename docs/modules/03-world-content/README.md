# M3 · 世界内容包与内容编译器

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 模块 / 层级 / 阶段 | M3 · Layer 2 可插拔卡带层与纯数据包 · 阶段 3 |
| 启动门槛 | [M1 微内核地基](../01-kernel-core/README.md)和 [M2 运行底座](../02-kernel-runtime/README.md)均验收通过 |
| 并行关系 | M3、[M4 世界导演](../04-world-director/README.md)、[M5 互动与媒体](../05-interaction-and-media/README.md)同层，可并行实施，彼此不 `import`；M3 的两张卡带也不互相导入 |
| 建议 GitHub Milestone / Labels | `v2.0 · 阶段 3：业务卡带` / `module:m3`、`layer:2`、`phase:3` |
| 导航 | [模块任务总索引](../README.md) |

## 2. 模块定位与红线

M3 负责内容的加载、编辑、采集编译与审批，并提供首发地图、人物、玩家档案和序幕数据。导演如何推演、互动模块如何推送，不属于 M3。

- **只向下依赖微内核。** 通过契约、注入服务、`EventBus` 和 `Registry` 协作；严禁导入其他业务卡带，尤其是 `mod_proactive`、`mod_visual_nai`，也不能让编译器去调用内容包卡带的内部方法。
- **角色就是数据。** 莉音、散华等角色差异写入 JSON 和 `ext`，不写具体角色 ID 分支；玩家关系统一是 `角色 → player`，NPC 可互评。不得复制微内核唯一绑定校验、数值限幅或广播逻辑。
- 源码给关键校验、事务边界和降级行为写详细中文注释，不设机械行数上限。目录按插件相对位置推导，配置允许覆盖；接口和日志使用中文并脱敏，首发数据不带真实密钥、会话标识或主机信息。

## 3. 子模块树与分派策略

| 子模块 | 负责范围 | 分派与验收依赖 |
|---|---|---|
| [M3.1 世界内容包卡带](./01-world-packs-module/README.md) | 热加载、导入校验、字段锁、地图与角色编辑、关系微调、导出 | M1、M2 验收后可单独派发；用合成数据先验收导入规则 |
| [M3.2 内容自动编译器](./02-content-compiler/README.md) | 三类采集源、Wiki 安全抓取、草案与 Diff 审批 | 仅依赖内核契约，可与 M3.1、M3.3 并行；集成时共同验证 `locked_fields` |
| [M3.3 首发世界数据包](./03-starter-packs-data/README.md) | 今州、黑海岸、首发角色、玩家占位档案、序幕暗线 | 可按数据模型并行编写；最终用 M3.1 的真实加载路径做整包导入验证 |

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 规划源码：两张卡带 | `../../../modules/mod_world_packs.py`、`../../../modules/mod_content_compiler.py` | `modules/mod_world_packs.py`、`modules/mod_content_compiler.py` |
| 规划数据：首发世界包 | `../../../world_packs/**` | `world_packs/**` |
| 规划验证文件（获准才入库） | `../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

如果用户批准入库共享测试文件，由一名代理串行收拢用例；各任务不要并发编辑同一个测试文件。

## 4. 必读参考材料

| 文档 | 重点 |
|---|---|
| [协作分工规范](../../../AGENTS.md) | 主线程统筹验收，Claude CLI 查文件、实施、执行；本规范优先 |
| [总架构](../../arch/01_ARCHITECTURE.md) | 单向依赖、角色数据化、首发内容、采集源插槽 |
| [数据契约](../../arch/02_DATA_CONTRACT.md) | `RegionPack`、`LocationNode`、`CharacterProfile`、`PlayerProfile`、`StoryArc`、字段锁、通道绑定与关系方向 |
| [接口契约](../../arch/03_API_CONTRACT.md) | 第三节 `world_packs` 和 `content_compiler` 的 `RouteSpec`，以及响应和密钥脱敏 |
| [会话手册](../../arch/05_SESSION_PLAYBOOK.md) | 阶段 3 前置、全局验收、动态控内存、推送确认 |

## 5. 主线程统筹编排提示词

```text
负责阶段 3 的 M3 统筹与验收。先确认 M1、M2 已验收，按 AGENTS.md 先确认 T3 编排能力，再用 delegate_task 派给 Claude CLI（默认 claudeAgent / group/smart-split）；不可用就报告，不改为主线程亲自执行。按本页三项子任务分派，附各自 README 的实施提示词、只读参考、允许写入的路径和离线验收项。三个代码/数据工作面可以并行，共用测试文件如获准入库只由一个任务汇总。先分别验收加载、编译、数据，再联验首发整包导入和审批锁；不得用同层卡带的直接调用做集成。要求代理回传改动路径、验证命令、实证和未通过项；主线程只读复核关键差异并汇报子线程链接。未经用户审阅确认不推送 GitHub，不部署。
```

## 6. 汇总验收标准（DoD）与建议 PR 合并顺序

- [ ] 全部首发 JSON 通过 Pydantic 强校验和真实导入；首发地图连通、角色及暗线引用有效；缺默认玩家地点或角色默认地点时回退到首个可用安全屋/枢纽，并有中文警告证据。
- [ ] `location/save` 单条和 `locations[]` 批量保存均通过；同类型同会话启用绑定冲突返回 `409 SESSION_BINDING_CONFLICT` 且保留原绑定；停用不占名额、重新启用仍走事务校验。
- [ ] Mock 覆盖三类采集、草案与 Diff、审批 `locked_fields` 保护（含审批前已被人工锁定的字段），以及 Wiki URL 防 SSRF（拦截私网/回环/链路本地、限制超时与体积）；不访问真实内网或外部服务。
- [ ] `world_packs/*`、`content_compiler/*` 路由与契约一致；关键日志和导出脱敏；无同层卡带导入、角色硬编码或绝对主机路径。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

**建议 PR 合并顺序：** 先合 M1、M2，再合 M3.1（稳定导入与编辑口径）→ M3.3（实测首发整包导入）→ M3.2（收拢审批与 M3 回归）；M3.2 可提前开发，独立验收后也可单独审阅。PR 列明改动和验证结果、附建议合并顺序，不含内部审阅文本；提交到 GitHub 前先请用户审阅确认。
