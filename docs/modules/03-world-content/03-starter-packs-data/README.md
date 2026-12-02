# M3.3 · 首发世界数据包

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 归属 | [M3 世界内容包与内容编译器](../README.md) · Layer 2 配套纯数据 · 阶段 3 |
| 依赖与并行 | M1、M2 验收后按数据契约编写；可与 M3.1、M3.2 并行，实包导入验收依赖 M3.1 |
| 导航 | [模块任务总索引](../../README.md) |

## 2. 引用材料与路径清单

先读[协作分工规范](../../../../AGENTS.md)、[总架构的首发阵容](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)、[接口契约](../../../arch/03_API_CONTRACT.md)和[会话手册的全局调度与验收准则](../../../arch/05_SESSION_PLAYBOOK.md)。前置任务参见 [M1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[M2 运行底座](../../02-kernel-runtime/README.md)与 [M3.1 加载验收](../01-world-packs-module/README.md)。

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 前置：强类型模型与推荐值 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 前置：导入与持久化验证 | `../../../../modules/mod_world_packs.py`、`../../../../kernel/database.py` | `modules/mod_world_packs.py`、`kernel/database.py` |
| 产出：今州 | `../../../../world_packs/regions/jinzhou.json` | `world_packs/regions/jinzhou.json` |
| 产出：黑海岸 | `../../../../world_packs/regions/black_shores.json` | `world_packs/regions/black_shores.json` |
| 产出：调月莉音 | `../../../../world_packs/characters/rio.json` | `world_packs/characters/rio.json` |
| 产出：今汐 | `../../../../world_packs/characters/jinhsi.json` | `world_packs/characters/jinhsi.json` |
| 产出：长离 | `../../../../world_packs/characters/changli.json` | `world_packs/characters/changli.json` |
| 产出：散华 | `../../../../world_packs/characters/sanhua.json` | `world_packs/characters/sanhua.json` |
| 产出：秧秧 | `../../../../world_packs/characters/yangyang.json` | `world_packs/characters/yangyang.json` |
| 产出：吟霖 | `../../../../world_packs/characters/yinlin.json` | `world_packs/characters/yinlin.json` |
| 产出：玩家占位身份 | `../../../../world_packs/player.json` | `world_packs/player.json` |
| 产出：序幕与初始暗线 | `../../../../world_packs/arcs/prologue_arrival.json` | `world_packs/arcs/prologue_arrival.json` |
| 规划验证文件（由主线程协调，获准才入库） | `../../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

## 3. 实施提示词

```text
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M3.3。确认 M1、M2 已验收。先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README 和 M1 模型；用 M3.1 的加载入口只读联验。只写 world_packs/ 下本页列出的十个 JSON，不改源码，不写 JSON 注释或生产秘密。实现今州 6~7 节点（含 jinzhou_safehouse 与信标、鎏金/玉青）和黑海岸 4~5 节点（星海蓝/莹蝶青、信标连通今州）；实现调月莉音 visitor/main、subtle_reactive 光环、stranger 初识、5 档尺度、精确视觉标签，以及今州五位常驻角色（含散华的异常频率视界钩子）。player.json 固定 id="player"；prologue_arrival.json 描述终端加密频段初遇和初始暗线。详细表现放在模型描述或 ext 中，不靠角色 ID 写业务分支。离线用 Pydantic 逐文件校验、检查跨引用并真实导入，动态控内存 <90%。共享测试文件须经用户批准；不自行推送、部署或建真实 Bot。
```

## 4. 详细功能规格与防踩坑红线

- **瑝珑·今州：** `jinzhou.json` 主色 `#d4af37`（鎏金）、辅色 `#2fb8a6`（玉青）；6～7 个节点，含 `jinzhou_safehouse` 安全屋和中枢 `beacon`。每个节点有中文氛围描述、归一化坐标和有效邻接。
- **黑海岸：** `black_shores.json` 主色 `#4d9eff`（星海蓝）、辅色 `#5ce1d6`（莹蝶青）；4～5 个节点，经中枢信标与今州联通。节点 ID 全局唯一，`region_id` 与所属包一致，跨区连边仅显式指向信标，不靠导演补坐标。
- **调月莉音：** `rio.json` 为首位主角色（`active_tier="main"`），`origin_type="visitor"`，来自《蔚蓝档案》的基沃托斯，因空间/频率异常落在今州。`visual.halo_mode="subtle_reactive"`，`visual.danbooru_tag="rio (blue archive)"`；初始对玩家关系 `stranger`，按 `stranger`、`acquaintance`、`trusted`、`close`、`bonded` 给出逐档互动边界，保留高冷克制和笨拙温柔，不写成初见就亲密或默认顺从。若初始化关系边，只允许 `rio → player`，按加载器契约存储，不自创核心字段。
- **今州五女：** 今汐 `jinhsi`、长离 `changli`、散华 `sanhua`、秧秧 `yangyang`、吟霖 `yinlin` 为 `resident` 常驻配角；各自具备可用于推演的人设、风格、行程和视觉特征。散华通过 `cross_world_hooks` 的视界察觉莉音的异常频率，不借异常直接知晓对方身世。配角通道默认留空，首发包不携带任何实际绑定信息。
- **玩家与开场：** `player.json` 遵循 `PlayerProfile`，`id="player"`，身份留作可自定义的占位档案，家园位置引用有效节点。`arcs/prologue_arrival.json` 遵循 `StoryArc`，以终端加密频段的克制试探建立「初遇」和待推进的初始暗线；不替玩家发言、移动或承诺，不绑定真实 Bot 或会话。

## 5. DoD 验收清单

- [ ] 十份 JSON 可被相应 Pydantic 模型读取，继而通过 M3.1 加载器的真实离线导入。导入后逐项核对地图色值、数量、信标连通性、有效引用、首发人物、关系起点、玩家 ID 和序幕暗线。
- [ ] 用离线合成副本验证去掉默认节点时能回退首个可用安全屋/枢纽，并有中文警告；不修改正式首发包来迁就测试夹具。
- [ ] 对 [M3 汇总 DoD](../README.md) 交叉验收：M3.1 收齐单/批地点保存、绑定 409 和停用不占名额；M3.2 收齐 Mock 草案/Diff、`locked_fields` 与 Wiki 防 SSRF，本任务提供完整首发导入实证。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.3 今州、黑海岸与首发角色数据`，使用 M3 Milestone/Labels，并标明 M3.1 是实包导入验收前置而非编写阻塞。PR 仅包含数据和经批准的验证文件，附十个文件清单、模型验证/导入结果与推荐合并顺序；建议在 M3.1 之后合并。不含内部审阅文本或真实身份、密钥、主机信息；云端推送须先经用户审阅确认。
