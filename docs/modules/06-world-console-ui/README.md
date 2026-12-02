# M6 · 《鸣潮》主题可插拔世界控制台

## 1. 元信息

| 项 | 说明 |
|---|---|
| 编号 / 层级 / 阶段 | M6 / Layer 3 薄壳与控制台 / 阶段 2 |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1 微内核地基](../01-kernel-core/README.md)验收后与 [M2 运行底座](../02-kernel-runtime/README.md)并行。可仅依据 `03`/`04` 契约提前以 Mock 模式开发；M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 模块内并行 | `01-theme-and-shell` 先行，挂载、API、store 和基础样式约定稳定后，`02`～`06` 五路并行 |
| 联调关系 | [M3 内容包与编译](../03-world-content/README.md)、[M4 导演](../04-world-director/README.md)、[M5 对话与媒体](../05-interaction-and-media/README.md)按契约提供业务接口，不阻塞 Mock 开发；[M7 总装](../07-assembly-and-deploy/README.md)接真实 Bridge |
| GitHub | 建议 Milestone `v2.0 / M6`；Labels `module:m6`、`layer:3`、`frontend` |
| 导航 | [模块任务总索引](../README.md) |

## 2. 模块定位与红线

- 前端只依赖 Bridge API 和声明式 `manifest`，不直接耦合后端卡带、同层面板不相互 `import`。壳不硬编码标签页或卡带设置项；角色、主题色与光环由数据驱动，禁止按特定角色 ID 分支。
- 使用原生 HTML/CSS/ES Module，相对资源路径承接插件页鉴权，零构建、零外部 CDN；动态内容一律走 `textContent` 或严格 `escapeHtml()`，不把不可信数据直接拼入 `innerHTML`。使用详细中文注释说明动态挂载、状态与安全边界；交互说明和错误使用易懂中文。
- 动画目标 60fps，动效以 `transform`、`opacity` 为主，支持 `prefers-reduced-motion`；浅深主题自动跟随 AstrBot。对 1440 / 1024 / 390 px 三档逐一实测，Flex/Grid 子项 `min-width: 0`，长文与按钮防溢出。
- **所有前端子代理在设计和编码前必须先查看第 4 节的对应参考图。** 外壳和面板以 `界面参考.webp` 统一盘古终端视觉：左侧窄导航、顶部轻量工具区、中央适度留白、主操作集中在右下；近黑靛蓝至冰青雾白的天穹雾感、克制的竖向光柱，四芒星只锚定主焦点；顶栏时钟和 Tick 编号用衬线，时钟/Tick/配额/用量用等宽数字，正文用清晰的中文无衬线。面板为 1px 发丝线，主操作为双层内描边胶囊。不照搬截图账号、UID、空编队槽或多余背景动效；参考图不改变浅深双主题、大区动态色、防 XSS 与 `manifest` 动态挂载约束。
- **待办以 [03_API_CONTRACT.md](../../arch/03_API_CONTRACT.md) 为准**：查询 `GET console/mod/chat_bridge/todos`；新增/修改/完成/取消 `POST console/mod/chat_bridge/todo/save`（写入路径使用单数 `todo`）。

## 3. 子模块树与分派策略

| 子模块 | 交付 | 分派与衔接 |
|---|---|---|
| [M6.1 主题与外壳](./01-theme-and-shell/README.md) | 页面骨架、双主题、Bridge/Mock、store、面板挂载管理 | 先定 `mount`/`unmount`、公用 API、状态与样式 |
| [M6.2 地图](./02-map-view/README.md) | 60fps 拓扑、地点编辑、底图、详情与待办提示 | 依壳约定；消费站点、角色、待办、空投 API |
| [M6.3 编年史](./03-panel-chronicle/README.md) | 暗线、剧情时间轴、微型剧场、主动与生图记录 | 依壳约定；消费导演和 M5 日志 API |
| [M6.4 角色](./04-panel-characters/README.md) | 档案、衣橱、关系、待办、私密日记 | 依壳约定；消费世界包、导演与对话桥接 API |
| [M6.5 编译器](./05-panel-compiler/README.md) | 三种来源、可视化表单、Diff、审批 | 依壳约定；消费 M3 编译器 API |
| [M6.6 设置与调试](./06-panel-settings-and-debug/README.md) | 双时钟、动态表单、通道向导、快照与排障 | 依壳约定；维护调试开关与全站状态同步 |

## 4. 必读参考材料

[协作规范](../../../AGENTS.md)优先；以 [API 契约](../../arch/03_API_CONTRACT.md)（Bridge、数据形状和路由）与 [UI 规范](../../arch/04_UI_SPEC.md)为主，补读 [总架构](../../arch/01_ARCHITECTURE.md)第六节、[数据契约](../../arch/02_DATA_CONTRACT.md)及 [会话手册](../../arch/05_SESSION_PLAYBOOK.md)的默认波次与全局验收准则。

### 视觉与地图参考图（`docs/images/`）

| 参考图 | 分辨率 | 画面与定位 |
|---|---|---|
| [界面参考.webp](../../images/界面参考.webp) | 1920 × 1080 | 《鸣潮》编队界面；M6 外壳和全部面板的视觉层次、配色与控件语言主参考。 |
| [今州.webp](../../images/今州.webp) | 2560 × 1440 | 瑝珑 · 今州夜景，靛蓝/雾蓝、青色星光与暖金灯火；首发 `jinzhou` 的动态配色与地图氛围参考。 |
| [黑海岸.webp](../../images/黑海岸.webp) | 2560 × 1440 | 黑海岸夜海星塔，蓝黑/冷灰蓝、淡紫植被与暖灯；首发 `black_shores` 的动态配色与地图氛围参考。 |
| [黎那汐塔.webp](../../images/黎那汐塔.webp) | 2560 × 1440 | 黎那汐塔（拉古那水城），海蓝/云白、砂岩米与陶瓦橙；仅作后续大区扩展参考。 |
| [拉海洛地图.webp](../../images/拉海洛地图.webp) | 1920 × 1080 | 拉海洛（Lahai-Roi）暮光环形设施，金橙/粉紫、苔绿与冷灰；仅作后续大区扩展参考。 |

四张大区图都是 16:9 透视场景，只用于配色、Mock 和地图氛围底图参考，不是俯视测绘地图，不能据此推算节点坐标。黎那汐塔与拉海洛不可写入首发逻辑；真实底图和大区主/辅色仍由大区数据驱动。

### 规划源码路径

| 相对本文件目标路径 | 仓库根路径 |
|---|---|
| `../../../views/world_console/index.html` | `views/world_console/index.html` |
| `../../../views/world_console/styles/tokens.css`、`../../../views/world_console/styles/app.css` | `views/world_console/styles/tokens.css`、`views/world_console/styles/app.css` |
| `../../../views/world_console/js/api.js`、`../../../views/world_console/js/store.js`、`../../../views/world_console/js/shell.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js`、`views/world_console/js/shell.js` |
| `../../../views/world_console/js/map_view.js` | `views/world_console/js/map_view.js` |
| `../../../views/world_console/js/panels/chronicle.js`、`../../../views/world_console/js/panels/characters.js` | `views/world_console/js/panels/chronicle.js`、`views/world_console/js/panels/characters.js` |
| `../../../views/world_console/js/panels/compiler.js`、`../../../views/world_console/js/panels/settings.js` | `views/world_console/js/panels/compiler.js`、`views/world_console/js/panels/settings.js` |

## 5. 主线程统筹编排提示词

```text
按 AGENTS.md 由主线程通过 T3 delegate_task 向 claudeAgent 派发。默认 M1 验收后与 M2 并行；若先按 03/04 做 Mock，约定 M1 契约和 manifest() 落定后核对字段。
每份 M6 任务书必须附对应参考图。所有前端子代理在设计和编码前先查看界面参考.webp，按第 2 节统一导航、留白、配色、字体和控件；主题和地图任务还必须先查看四张地区透视氛围图。首发仅今州与黑海岸，黎那汐塔与拉海洛仅作数据驱动的扩展参照。保留浅深双主题、大区动态色、防 XSS 与 manifest 动态架构，不照搬参考截图的账号、UID、空编队槽和多余背景动效。
先让 M6.1 交付动态 mount/unmount、统一 API/Mock、store 和主题框架；验收接口后将 M6.2～M6.6 分给五路，各自只写本面板，公共改动回交外壳负责人。用 Mock 验收 1440/1024/390 三视口 × 浅深两主题、纯净/调试/报错状态与全部操作，汇报实证与待接真实 API 的项目；不擅自部署或推送。
```

## 6. 汇总验收标准与 PR 合并顺序

- [ ] 对照界面参考图验收共同视觉语言，确保不同信息密度下可读，不复刻截图的账户信息或装饰动效。四芒星/菱形信标、亚克力与 60fps 声波成立；异常时有克制红脉冲，切大区时自定义主/辅色过渡 420ms；`<html data-theme>` 随宿主浅深切换，光环按 `visual.halo_mode` 与角色状态触发。
- [ ] Bridge 先 `ready()`，`apiGet` / `apiPost` 用 `try/catch` 与 `normalizeBridgeError` 归一化非 2xx；`asset://` 走内存 Blob URL → Cache API（降级 IndexedDB）→ `GET console/assets/get`，最后一个使用者释放后回收 Blob URL；壳按 `manifest.panels` 动态懒加载并卸载，设置按 `modules`/`llm_purposes` 渲染；Mock 覆盖纯净、调试、模拟报错、暗线、待办、主动与生图记录。
- [ ] 地图缩放/平移、等高线与拖拽底图、无音区红雷达、头像位移/同地徽标/玩家星标、自动排版坐标留边 `[8, 92]`、批量保存和「撤销上次排版」、拖拽编辑与在场角色待办/移动/空投全部可用。
- [ ] 编年史活跃暗线折叠、筛选/时间轴、微型剧场、远程徽标、仅调试可见 Trace 与「主动联系与生图记录」副页签（包含配额）均正确；角色区验证头像上传、三进度条、衣橱、休眠、认知词墙、`short_term_goal` / `aftermath_hook`、首发有向关系及微调、待办新增/修改/完成/取消、私密日记；编译器按精确 DTO 验收三种来源、Diff、审批/丢弃，锁定项不可覆盖，编译器不可改 `channel_bindings`、`active_tier`。
- [ ] 设置验证动态卡带/模型、双时钟、今日 LLM 调用与 Token、巡航设置及状态、闲置分钟、玩家身份、VoceChat 三步/会话下拉/主绑定/`409`/人格模式、手动存读删与自动快照最近 14 份、导出；默认纯净保留普通手动 Tick、报错仅显示小红点；强制主动、演练和重置序幕仅在调试工具箱可用。验证 `✦ DEBUG`、日志筛选/追踪/复制、`logs/clear` 两种模式和脱敏导出，关闭调试后后端返回 `403 DEBUG_MODE_REQUIRED`。
- [ ] 不信任后端、用户及外部文本，严禁未转义 `innerHTML`；零构建、零外部 CDN，骨架屏、中文 Toast、防连点齐备。**浏览器实测 1440 / 1024 / 390 px × 浅/深主题共六种组合**，检查布局无横向溢出、重叠或异常截断，检查地图与声波 60fps；记录浏览器、视口、模式和结果。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

建议 M1 契约落定后先合 M6.1；再按 `02` → `03` → `04` → `05` → `06` 顺序审阅/合并独立面板（实施阶段不必串行），完成全站 Mock 验收后交 M7 真机接线。PR 写明契约、实证与建议合并顺序，不含内部审阅稿或凭据；未经用户审阅确认不推送。
