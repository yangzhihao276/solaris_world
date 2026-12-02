# M6.1 · 主题令牌、Bridge 与外壳

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行。若仅依 `03`/`04` 契约提前以 Mock 模式开发，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 交接 | 对接 [注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[素材](../../01-kernel-core/04-assets/README.md)和 [控制台服务](../../01-kernel-core/05-console-service/README.md)；先交付共用接口，再并行派发其余五个面板 |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)的插件页接线、[数据契约](../../../arch/02_DATA_CONTRACT.md)的面板声明与本地素材、[API 契约](../../../arch/03_API_CONTRACT.md)第一/二节、[UI 规范](../../../arch/04_UI_SPEC.md)与 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

设计和编码前先查看主参考 [界面参考.webp](../../../images/界面参考.webp) 与四张大区场景图：首发 [今州.webp](../../../images/今州.webp)、[黑海岸.webp](../../../images/黑海岸.webp) 用于校准配色与 Mock 预览；[黎那汐塔.webp](../../../images/黎那汐塔.webp)、[拉海洛地图.webp](../../../images/拉海洛地图.webp) 仅供扩展配置和 Mock 验证参考，不进入首发。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../views/world_console/index.html` | `views/world_console/index.html` | 页面骨架 |
| `../../../../views/world_console/styles/tokens.css`、`../../../../views/world_console/styles/app.css` | `views/world_console/styles/tokens.css`、`views/world_console/styles/app.css` | 双主题令牌与公共样式 |
| `../../../../views/world_console/js/api.js`、`../../../../views/world_console/js/store.js`、`../../../../views/world_console/js/shell.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js`、`views/world_console/js/shell.js` | API、状态与壳 |

## 3. 实施提示词

```text
设计和编码前先查看第 2 节五张参考图。将轻顶栏、左侧窄导航、中央留白、右下主操作、近黑靛蓝到冰青雾白天穹雾感、克制的竖向光柱、四芒星主焦点、衬线层级与等宽数字、1px 发丝线及双层内描边胶囊写入 tokens.css 与 app.css。同步 AstrBot 的浅深主题（html[data-theme]），两主题正文均满足 WCAG AA ≥ 4.5:1。用今州、黑海岸对照首发动态氛围色；以黎那汐塔、拉海洛检验 theme_accent/theme_secondary 的配置扩展能力，不写死后续大区。
只实现外壳的六个目标文件。先定 manifest 动态挂载、mount/unmount、api/store/toast、状态和主题交接面，再实现 AstrBot Bridge 及可切换的离线 Mock。用四芒星和亚克力、声波与色温呈现盘古终端，不硬编码角色和卡带导航；对安全、生命周期及鉴权相对路径写详细中文注释。用浏览器按三视口双主题查骨架、导航与异常状态，不新增测试文件，汇报可复现实证。
```

## 4. 详细功能规格与防踩坑红线

1. **骨架与主题**：`index.html` 只提供顶栏、导航槽、主视图、Skeleton、全局弹窗/Toast，资源通过相对路径继承插件页鉴权；零 npm 构建、零外部 CDN。`tokens.css` 定义浅深主题、近黑靛蓝至冰青雾白的天穹雾感、淡金选中态和清晰的中文无衬线正文。顶栏时钟与编年史 Tick 编号用衬线；时钟、Tick、配额和用量统一使用 `font-variant-numeric: tabular-nums`，字体不支持时用等宽数字回退。`app.css` 落实轻顶栏、窄导航、大比例留白、桌面右下主操作（窄屏底部）、1px 发丝线面板边缘、双层内描边胶囊主按钮、菱形信标、亚克力玻璃与 8px 网格。竖向光柱极克制，`✦` 四芒星只锚定选中节点或主操作等主要焦点，不铺满页面或做霓虹描边。不复刻账号、UID、空编队槽或多余背景动效。同步宿主主题至 `<html data-theme="dark|light">`，两主题正文与其实际背景的对比度满足 WCAG AA ≥ 4.5:1。对照今州与黑海岸校准首发氛围（不覆盖 UI 规范指定的配色），大区主辅色统一读 `theme_accent` / `theme_secondary` 并 420ms 过渡；黎那汐塔与拉海洛只验证相同字段的纯数据驱动扩展，不给首发逻辑增加大区分支。顶栏 Canvas/SVG 60fps 细线声波，平静缓波和无音区红脉冲区分；统一 160ms/280ms/420ms、`cubic-bezier(0.22, 1, 0.36, 1)`，位移动效仅用 `transform`/`opacity` 且支持 `prefers-reduced-motion`。
2. **Bridge 与错误**：`api.js` 用 `window.AstrBotPluginPage`，先 `await ready()`，再调用 `apiGet(endpoint, params)` 或 `apiPost(endpoint, body)`。只传 `console/...` 短路径，不加插件前缀/开头斜杠；按 [API 契约 §一-3](../../../arch/03_API_CONTRACT.md#3-前端-apijs-参考封装) 在 `apiGet`/`apiPost` 中用 `try/catch` 包住 Bridge 就绪、调用与解包：成功仅返回 `data`，非 2xx Promise reject 或错误回包统一经 `normalizeBridgeError` 转为 `{status: "error", http_status, code, message}` 形状的 `Error`。兼容 `body/data/response/error/message` 包装、JSON 字符串或 `Response`，保留可恢复的真实状态和业务码；HTTP 状态取不到为 `null`，错误体丢失时用本地中文兜底，不回显上游原文。用中文 Toast，禁止原生 `alert`；提交时锁定防连点。
   - **`resolveAssetUrl()`**：普通 HTTP(S) URL 直接返回，空值/失败用默认占位。对 `asset://<asset_name>`，缓存按插件、宿主、登录用户隔离，以不带前缀的 `assetName`（`sha256[:16].<ext>`）为键。依次查内存 Blob URL（合并并发读取）→ Cache API（`Response` 读回 Blob；不可用/读写失败降级 IndexedDB）→ `GET console/assets/get`（Query `{name: assetName}`）。后端 `data_url` 解码为 Blob 后按键写持久缓存，再 `URL.createObjectURL(blob)` 登记内存并渲染；持久缓存不可用/超限仍可用内存，禁止把 Base64 放入 DOM。换图/卸载释放引用，最后一个使用者释放才 `URL.revokeObjectURL` 并从内存删除；保留持久缓存。迟到响应不能回填旧图，无使用者则回收新 URL。
3. **Mock 与 store**：提供显式离线预览入口，Mock 模拟同一请求/错误结构，覆盖纯净、调试、报错日志、活跃暗线、待办、主动联系/生图记录和关键面板操作；不要把真实后端失败悄悄当成 Mock 成功。`store.js` 单向响应式发布/订阅；切走面板清理订阅、事件、轮询和动效。
4. **`shell.js`**：首屏 `GET console/manifest` + `GET console/bootstrap`，按 `manifest.panels` 描述排序生成标签与角标，安全限定相对模块路径，动态导入 `module_js`。面板接口 `mount(container, {api, store, toast})` / `unmount()`；后续状态可走轻量 `console/status`。调试开关同步顶栏 `✦ DEBUG`；纯净态仅在设置 Tab 显示近 24 小时错误红点。新增面板仅登记 manifest，不修改壳中的固定 Tab 列表。
5. **防 XSS 与溢出**：动态文本使用 `textContent` 或严格 `escapeHtml()`，不直接拼入 `innerHTML`；验证 URL/CSS 数据用途，不把正文转义当作 URL 安全校验。Flex/Grid 子项 `min-width: 0`；长文 `overflow-wrap: anywhere`，徽章/按钮 `white-space: nowrap`；390px 抽屉改底部上拉。

## 5. DoD 清单

- [ ] 浏览器检查首屏 Skeleton、动态 Tab/角标、面板卸载、素材缓存，且新增 Mock 面板无需改壳；Mock 能切换纯净/调试/报错、显示暗线/待办/主动与生图记录。
- [ ] 实测 1440 / 1024 / 390 px × 浅深双主题，检查天穹雾感、克制光柱、四芒星焦点、1px 发丝线、双层内描边胶囊及衬线层级，验证等宽数字刷新不跳动；两主题正文对比度 ≥ 4.5:1，验证今州/黑海岸的 420ms 切色和后续大区仅靠配置切色；同时检查声波、减少动效、超长文、Toast 与无横向溢出，记录浏览器与结果。
- [ ] Bridge 调用符合 `03`：Mock 验证直接和嵌套成功包、非 2xx reject、状态与业务体分层、丢包中文兜底及 `http_status=null`；素材验证并发去重、持久命中不请求后端、Cache API 降级 IndexedDB、换图/卸载及迟到响应的回收。无未转义 HTML、外部 CDN 或构建依赖。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M6`；Labels `module:m6`、`submodule:theme-and-shell`。先于五面板合并，PR 附共用接口、Mock 操作与六格视口主题证据；未经用户审阅确认不推送。
