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
| 前置：版本目录和交付清单 | `../../../../maps/` | `maps/` |
| 产出：调月莉音 | `../../../../world_packs/characters/rio.json` | `world_packs/characters/rio.json` |
| 产出：今汐 | `../../../../world_packs/characters/jinhsi.json` | `world_packs/characters/jinhsi.json` |
| 产出：长离 | `../../../../world_packs/characters/changli.json` | `world_packs/characters/changli.json` |
| 产出：散华 | `../../../../world_packs/characters/sanhua.json` | `world_packs/characters/sanhua.json` |
| 产出：秧秧 | `../../../../world_packs/characters/yangyang.json` | `world_packs/characters/yangyang.json` |
| 产出：吟霖 | `../../../../world_packs/characters/yinlin.json` | `world_packs/characters/yinlin.json` |
| 产出：玩家占位身份 | `../../../../world_packs/player.json` | `world_packs/player.json` |
| 产出：序幕与初始暗线 | `../../../../world_packs/arcs/prologue_arrival.json` | `world_packs/arcs/prologue_arrival.json` |
| 产出：初始关系与 NPC 有向互评 | `../../../../world_packs/relations.json` | `world_packs/relations.json` |
| 规划验证文件（由主线程协调，获准才入库） | `../../../../tests/test_m3_packs_compiler.py` | `tests/test_m3_packs_compiler.py` |

## 3. 实施提示词

```text
按 AGENTS.md 实施首发世界内容。使用本页的 9 份 JSON，通过 M3.1 实际导入验证角色、家园和序幕地点引用。保持调月莉音的访客身份、光环和初识关系，以及五名常驻角色的人设。逐条验证下文的初始有向关系。
```

## 4. 详细功能规格与防踩坑红线

- **信标位置**。世界包的地点取所选目录的 `kuro_id`。`DEFAULT_LOCATION_ID` 是玩家家园的模型默认值。序幕的地点引用保存在 `ext.world_map.location_ids`。分区、信标与路线随 `maps/` 交付。
- **调月莉音：** `rio.json` 为首位主角色（`active_tier="main"`），`origin_type="visitor"`，来自《蔚蓝档案》的基沃托斯，因空间/频率异常落在今州。`visual.halo_mode="subtle_reactive"`，`visual.danbooru_tag="rio (blue archive)"`；初始对玩家关系 `stranger`，按 `stranger`、`acquaintance`、`trusted`、`close`、`bonded` 给出逐档互动边界，保留高冷克制和笨拙温柔，不写成初见就亲密或默认顺从。`relations.json` 必须存 `rio → player` 的 `stranger` 初始边，不反向存储。
- **今州五女：** 今汐 `jinhsi`、长离 `changli`、散华 `sanhua`、秧秧 `yangyang`、吟霖 `yinlin` 为 `resident` 常驻配角；各自具备可用于推演的人设、风格、行程和视觉特征。散华通过 `cross_world_hooks` 的视界察觉莉音的异常频率，不借异常直接知晓对方身世。配角通道默认留空，首发包不携带任何实际绑定信息。
- **玩家与开场：** `player.json` 遵循 `PlayerProfile`，`id="player"`，身份留作可自定义的占位档案，家园位置引用有效节点。`arcs/prologue_arrival.json` 遵循 `StoryArc`，以终端加密频段的克制试探建立「初遇」和待推进的初始暗线；不替玩家发言、移动或承诺，不绑定真实 Bot 或会话。
- **初始关系：** `world_packs/relations.json` 严格采用数据契约的 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`；每条边使用 `source_id`、`target_id`、`stage`、`affection`、`trust`、`tags`、`latest_impression`、`updated_at`、`ext`，不使用 API 手写别名 `affinity` 或 `impression`。首发必含：
  - `rio → player`；
  - `jinhsi ↔ changli`、`jinhsi ↔ sanhua`、`yangyang ↔ jinhsi/sanhua/changli`（`↔` 拆为两条有向边，`/` 分别连接各角色）；
  - `sanhua → rio`（察觉异界微弱异常频率，不因此获知来历）；
  - `yinlin → jinhsi/changli`（两条单向边）。
  角色端点须引用首发角色；仅允许角色指向 `player`。首次随整包事务落库，重导按 `(source_id, target_id)` 用 `INSERT OR IGNORE` 保留已演化的关系。

## 5. DoD 验收清单

- [ ] 校验 **9 份 JSON**，使用 M3.1 实际加载入口验证出生点、角色、家园和暗线引用，并读回上述初始关系。演化后重导，验证同键关系的值保留且记录不重复。
- [ ] 用合成版本验证信标退役后的安全点回退与中文警告。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m3_packs_compiler.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M3.3 首发角色和世界内容`。实包导入验收依赖 M3.1，PR 附 9 份 JSON、跨引用校验及初始关系落库结果。
