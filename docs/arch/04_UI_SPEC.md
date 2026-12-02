# 《索拉里斯世界引擎》v2.0 前端设计规范（UI_SPEC）

> 视觉定位：**《鸣潮》盘古终端（Pangu Terminal）高阶美学 × 亚克力玻璃微动效 × 可插拔控制台外壳**
> 设计目标：**美观优雅、动画 60fps 丝滑、直观易用、清晰低耦合、尽量避免排版错位/溢出、浅色深色双主题自动跟随 AstrBot，且未来新增任意卡带面板零改外壳代码！**

---

## 一、《鸣潮》视觉美学系统（辨识度拉满，又与 AstrBot 原后台自然融合）

### 1. 五大《鸣潮》核心视觉语言
1. **声波频率微光条（Resonance Waveform）**：
   - 顶栏右侧内置一条极纤细的 **Canvas/SVG 60fps 实时频率波形**：世界平静时呈现温润的鎏金/玉青缓波；一旦某地点爆发「无音区异常」，波形轻微加速并泛起绯红脉冲，自带呼吸生命力且绝不刺眼。
2. **盘古终端几何与四芒星纹饰（✦ Solaris Geometry）**：
   - 借鉴《鸣潮》游戏内终端 UI 标志性的四芒星（`✦`）、45° 菱形「中枢信标」节点与 1px 极细金属高光线；
   - 搭配柔和圆角亚克力毛玻璃（`10px / 14px / 18px / 22px` 圆角 + `backdrop-filter: blur(18px) saturate(140%)`），与 AstrBot 原后台自然融合。
   - 以[《鸣潮》界面参考](../images/界面参考.webp)为基准：空灵深邃的天穹雾感渐变，从近黑靛蓝过渡到冰青雾白；竖向光柱只点到为止，四芒星（`✦`）只锚定主要焦点（如选中节点、主操作），不铺满页面或做成霓虹描边。不搬用截图内的账号标识。
   - 面板边缘用 **1px 极细发丝线**，主操作用**双层内描边胶囊按钮**，保持大比例留白；顶栏世界时钟和编年史 Tick 编号用精致衬线建立视觉层级，时钟、Tick 和配额/用量计数统一用等宽数字（`font-variant-numeric: tabular-nums`，字体不支持时用等宽数字回退），避免刷新时左右跳动。装饰不能压低正文对比度，浅色主题也沿用同一套层级。
3. **大区动态氛围色（Region-Adaptive Aura）**：
   - 地图切换大区时，页面顶部环境光晕与高亮主色以 `420ms cubic-bezier(0.22, 1, 0.36, 1)` 丝滑切换：
     - **瑝珑 · 今州**：**鎏金 `#d4af37` + 玉瓷青 `#2fb8a6`**（清雅东方山水与金玉意象）；
     - **黑海岸**：**泰缇斯星海蓝 `#4d9eff` + 莹蝶冰青 `#5ce1d6`**（深邃星海与数据光束意象）；
     - **未来新大区**（黎那汐塔 / 星炬学院 / 3.x / 4.x）：自动读取该大区 JSON 的 `theme_accent` 与 `theme_secondary` 动态变色！
4. **异界来客光环微光彩蛋（数据驱动，绝不按角色 ID 写死！）**：
   - 前端读取角色字段 `visual.halo_mode`（**严禁写死 `id === "rio"`**，未来新增任意 `halo_mode === "subtle_reactive"` 角色自动生效）：平静时无光环；当 `resonance_stability < 70` 或情绪剧烈波动时，头像顶沿浮现一圈**极细半透明银绯色光环微光**（纯 GPU `opacity + transform` 呼吸动效），细节感拉满。
5. **浅色 / 深色双主题全自动同步（`<html data-theme="dark|light">`）**：
   - **深色模式（索拉里斯夜航终端 · 贴近《鸣潮》原生菜单质感）**：曜石蓝黑底 `#0b0f17`（叠 4% 淡雅等高线网格）+ 暗烟亚克力 `rgba(19, 25, 36, 0.78)` + 鎏金 `#e5c16c` + 声骸青 `#38d9c0`；
   - **浅色模式（瑝珑云宣终端 · 契合 AstrBot 浅色后台）**：玉宣纸白 `#efeee8` + 高透亚克力白 `rgba(255, 255, 255, 0.80)` + 沉金 `#b88c2e` + 玉青 `#0f9d8a`（全文本满足 WCAG AA ≥ 4.5:1 对比度）。

---

## 二、可插拔前端外壳架构（永不锁死 UI 拓展）

前端**严禁写死固定 Tab 和固定设置项**，采用 **「轻外壳 + 动态加载 ES Module 面板」**：

```text
views/world_console/
├── index.html             # 极简骨架（顶栏 + 动态导航槽 + 主视图容器 + 全局弹窗/Toast）
├── styles/
│   ├── tokens.css         # 双主题设计令牌 + 动效曲线 + 间距网格
│   └── app.css            # 亚克力卡片、声波、抽屉、表格、响应式与防溢出样式
└── js/
    ├── api.js             # Bridge SDK 封装（按 03_API_CONTRACT 自包含示例）+ 本地资产缓存 + 本地 Mock 预览模式
    ├── store.js           # 极简响应式单向状态库（发布/订阅，杜绝乱改 DOM）
    ├── shell.js           # 读取 GET console/manifest → 动态渲染导航、懒加载 panels/*.js
    ├── map_view.js        # 交互地图组件（SVG+Canvas 60fps 缩放平移/拖拽/一键排版/空投）
    └── panels/            # 每个面板必须导出标准接口：export function mount(root, ctx) / unmount()
        ├── chronicle.js   # 编年史 + 暗线折叠栏 + 后台微型剧场回放 + 主动/生图记录副页签
        ├── characters.js  # 角色状态、衣橱、跨世界认知词墙、关系网、约定待办、信纸私密日记
        ├── compiler.js    # Wiki / 联网 / 视频内容自动编译与 Diff 审批台
        └── settings.js    # 动态设置中心（自动按 manifest 渲染卡带开关、中文表单与模型下拉）
```

- **动态挂载标准接口**：任何新面板 JS 只需导出 `mount(container, { api, store, toast })` 与 `unmount()`，注册到 `manifest.panels` 后**自动出现在导航栏、自动支持角标数字、自动按需懒加载**；
- **声明式设置中心自动渲染**：`settings.js` 除了固定区块（时间流速、玩家自定义身份、时光机存档），还会遍历 `manifest.modules` 自动生成每个卡带的「启停开关 + 中文表单项」以及 `manifest.llm_purposes` 自动生成全部 AI 模型下拉框——以后加新卡带，**一行前端设置页代码都不用写**；
- **P1-10 · 本地底图和头像的持久缓存**：`api.js` 的 `resolveAssetUrl(url)` 解析 `asset://<asset_name>`；普通 HTTP(S) 外链直接返回，空值或加载失败用默认占位图。缓存键取不带前缀的 `assetName`（`sha256[:16].<ext>`，内容变化即更换素材名）。缓存命名空间隔离插件和当前宿主/登录用户，不复用不同身份的旧缓存。
  1. 先查内存 `Map<assetName, objectUrl>`；命中立即复用，既不查磁盘也不走网络。并发解析同一键时合并进行中的读取。
  2. 内存未命中时优先查浏览器 **Cache API**（按 `assetName` 键保存 `Response`，由其读回 Blob）；Cache API 不可用或读写失败时降级 **IndexedDB**（同键保存 Blob）。持久缓存命中时直接用缓存字节，不请求后端。
  3. 持久缓存仍未命中才调用 `GET console/assets/get`（Query `{name: assetName}`）。将返回的 `data_url` 解码成 Blob，以该键写入持久缓存，再用 `URL.createObjectURL(blob)` 生成并登记内存 URL，**禁止把 MB 级 Base64 塞入 DOM**；浏览器存储不可用或超限时，本次仍可用内存 Blob 渲染。
  4. 切换底图或卸载面板时释放旧素材引用；最后一个使用者释放后调用 `URL.revokeObjectURL` 并删除对应 Map 条目，保留持久层供下次秒开。异步响应晚于底图切换或卸载时，不得回填旧图；无使用者的新 URL 同步回收。

---

## 三、首发 5 大核心面板体验规范

1. **交互地图与态势（默认首页）**：
   - 70% 交互拓扑地图（默认精致等高线底纹，支持为各大区**直接拖拽上传本地《鸣潮》手绘地图半透明底图**：用 `POST console/assets/upload` 的 `asset_url` 保存，再通过 `resolveAssetUrl()` 渲染；同区实线与跨区信标流光虚线、无音区红色雷达波纹、角色头像缓动位移、玩家金色星标，并保留「拖拽编辑节点」开关）。
   - **「✨ 一键自动舒展排版」**：先记录本区参与排版节点的 `{id, x, y}` 本地坐标快照，再做防重叠排版，所有输出坐标的 `x/y` 均严格钳位至 `[8, 92]`，为头像和标签留出画布边缘；通过 `POST console/mod/world_packs/location/save` 的 `{locations: [{id, x, y}]}` 一次原子保存，成功后以响应 `locations` 更新地图。该留边限制只用于自动排版，不改变手动坐标/API 的 `0..100` 范围。
   - **「撤销上次排版」**：本地按世界/大区留存最近一次成功批量排版前的坐标快照（包括原本在留边区间以外的坐标），点击后用同一批量接口原值重存；仅在重存成功后移除快照并更新画布。重新排版成功才替换快照；保存/撤销失败保留现有布局及上一次有效快照，用中文 Toast 提示，不默默部分覆盖。
   - 30% 右侧滑出详情抽屉（移动端自动变底部上拉抽屉）：地点氛围、在场角色（若玩家与角色同地点，显示「此刻面对面」徽标）、**在场角色关联的未完成待办提醒**、近期事件、快捷按钮「移动到这里」「在此空投事件」「编辑地点」；移动走 `POST console/player/move`，读取 `world_state` 与 `present_characters`。
2. **世界编年史、暗线进度与动态记录**：
   - **顶部「暗线进度」可折叠卡片栏**：展示 `active_arcs[]`（当前活跃暗线标题、进度条、牵涉角色、当前节点与下步伏笔），一目了然把握世界大势；
   - **主视图（编年史时间轴）**：对接 `GET console/mod/director/events`（`items/total/page/page_size`），按大区 / 角色 / 分类 / 仅看里程碑筛选；若 `scene_mode === "remote"`，显示「✦ 终端远程连线」徽标；手风琴展开 `dialogues` 的 **4～6 轮微型剧场**（角色气泡 + 斜体微动作）；`planned_moves` 不是已移动事实。可选 `trace` 仅在开启「开发者调试模式」后折叠展示，关闭时清除已加载的 Trace；
   - **内置副页签「主动联系与生图记录」**：直接对接 `GET console/mod/proactive/logs`、`GET console/mod/proactive/quota` 与 `GET console/mod/visual_nai/logs`，清晰呈现当日配额余量、角色发了哪些主动消息（或为何跳过：勿扰/冷却/未回复达上限）以及生图与降级记录。
3. **角色档案、关系网、约定待办与私密日记**：
   - 支持拖拽上传本地角色头像（存为 `"asset://..."`）；状态三进度条（心情/精力/共鸣稳定度）、当前穿搭与衣橱切换、活跃层级一键切换（可私聊主角色 / 常驻 / 偶遇 / **暂离休眠**，暂离角色保留全部回忆与日记）、异界来客认知词墙；
   - 关系阶段徽章 + 好感/信任双条（支持上帝视角微调，统一按 `角色 → player` 读写）；
   - **「约定待办（`PlayerTodo`）」区块**：由 `GET console/mod/chat_bridge/todos` 按 `character_id` 读取 `{items, total}`；新增、勾选完成、取消或修改一律用 `POST console/mod/chat_bridge/todo/save`，以响应 `todo` 局部更新列表。
   - **信纸质感「偷看私密日记」抽屉**：用 `GET console/mod/director/diaries` 指定 `character_id`，从 `items/total/page/page_size` 分页翻阅，不跨角色混用日记。
4. **内容自动采集编译器**：
   - 按 `manifest.content_sources` 选择联网搜索 / Wiki 链接 / 视频文稿，`POST console/mod/content_compiler/compile` 返回 `draft` 和 `diff`，在左右分栏预览并标记 `diff[].locked`。审批提交 `draft_id` 和可选 `patched_payload` 给 `POST console/mod/content_compiler/commit`；只允许修改草案中的可写字段，不显示 `channel_bindings` 或 `active_tier` 编辑控件。
5. **独立设置中心（全中文萌新友好）**：
   - 模型热切换下拉按 `manifest.llm_purposes` 与首屏 `available_providers` 生成；**今日 LLM 调用次数与 Token 消耗**独立显示，沿现实 `+08:00` 自然日，从 `GET console/bootstrap` 首次读取、用 `GET console/status` 的 `llm_usage_today` 刷新。展示 `call_count`、`prompt_tokens`、`completion_tokens`、`total_tokens`，按 `by_purpose` 列出各用途明细及中文标签；调试台也复用这组计数，不重复请求模型。
   - 时间流速（`realtime` / `scaled` / `paused`，倍速 1.0x～48.0x，标清现实墙钟与游戏世界日）、勿扰时段、每日主动/发图配额、单角色冷却、**闲置对话反哺分钟数**（默认 10 分钟）；**低功耗巡航开关**从 `world_state.low_power_enabled` 读取，通过 `POST console/clock` 更新，状态从 `GET console/status` 的 `low_power_mode` 和 `effective_tick_interval_minutes` 显示。默认提示「连续 48 小时没有玩家活动时自动降低心跳频率；收到私聊消息或玩家操作控制台即恢复」，后台轮询不算玩家活动。自定义阈值或倍率后显示实际配置，不把巡航误标为世界暂停。调试台也显示当前巡航状态与实际墙钟间隔。
   - 玩家身份自由编辑；
   - **VoceChat 独立 Bot 绑定向导**：提供 3 步中文指引（含 Docker 网桥隔离端口示例 `<DOCKER_BRIDGE_IP>:8081`），通过 `available_sessions` 下拉点选 AstrBot 已有会话。`bound_character_id` 可用于提示占用，以后端保存校验为准：`POST console/mod/world_packs/character/save` 返回 `409 SESSION_BINDING_CONFLICT` 时显示归一化错误的中文 `message`，保留表单输入；停用绑定不占跨角色名额。支持选择主绑定（`is_primary`）和切换**「对话人设模式（`persona_mode`）」**（默认「全权接管人设并兼容长期记忆」/ 可选「仅追加世界状态卡」）；
   - 卡带启停开关、**时光机存档/读档/删除手动快照**（列表清晰区分「每日自动快照（最多保留 14 份）」与「手动快照（永久保留、支持删除）」，读档前明确提示“只回滚剧情，保留模型设置、演练模式、Bot 密钥与已上传本地底图/头像”）、内容包一键导出，以及总控开关 **「开发者 / 调试模式」**。

---

## 四、日常纯净模式 vs 开发者调试模式（含实时日志与一键排障台）

1. **默认纯净游玩态（`debug_mode = False`）**：
   - 保留普通**「推进一次演化」**，只用 `POST console/mod/director/tick` 发送空对象，不附带 `force_proactive` 或 `dry_run`。隐藏测通道、测模型、强制主动、演练预览、重置序幕、底层 Trace 和日志管理操作；不要把普通推进称为「强制推演」。
   - 近 24 小时有 `ERROR` 时，仅在「设置中心」标签显示绯红小圆点：首屏用 `badges.recent_errors`，轮询用 `recent_error_count`，提示「发现 N 条运行报错，开启调试模式可查看与导出」。
2. **开发者调试态（`debug_mode = True`）**：
   - 顶栏右侧显示 `✦ DEBUG` 状态胶囊；设置中心展开**「开发者调试工具箱」**和**「实时运行日志台」**。普通推进仍使用同一标准请求；全局演练开关打开时，明确标注后端会仅返回预览。
   - **调试工具箱**：演练模式开关、通道/握手探测（`POST console/debug/channel/test`）、模型/JSON 探测（`POST console/debug/llm/test`），以及 `DEBUG/INFO/WARNING/ERROR` 日志级别切换。探测若返回 `ok:false`，展示 `detail_zh` 和 `latency_ms`，不要误报接口异常；模型可展开可选 `usage`。**「强制主动」**和**「演练预览」**分别向 `POST console/mod/director/tick` 发送 `{force_proactive:true}` 和 `{dry_run:true}`；**「重置序幕」**调用 `POST console/mod/director/prologue` 发送 `{action:"reset"}`，并在确认后执行。三项严格留在调试工具箱，后端校验 `debug_mode`，关闭时返回 `403 DEBUG_MODE_REQUIRED`。演练结果不当成已提交事件，不刷新为新 Tick；提示可能消耗模型额度，但不发手机、不落盘。
   - **实时运行日志台**：以 `GET console/debug/logs` 的 `items/recent_error_count/log_file_size_bytes` 支持级别、卡带、关键词筛选与定时刷新；点开任意日志行可按 `trace_id` 查同链路的脱敏堆栈。提供**「一键复制最近报错」**、**「一键导出脱敏排障包」**（`GET console/debug/logs/export`，下载响应的 `data`，不含 API Key）、**「清空视图」**和**「归档并清空」**。后两项先提示影响并确认，再分别调用 `POST console/debug/logs/clear` 的 `{archive:false}` 与 `{archive:true}`；成功显示 `cleared_count` 与可选 `archived_file`，刷新当前日志，失败保留原视图。关闭调试模式时停止日志轮询并清除调试数据视图。

---

## 五、丝滑动画、性能、防 XSS 安全与排版验收红线

1. **动画规范**：统一 `--ease-out-expo: cubic-bezier(0.22, 1, 0.36, 1)`，微交互 `160ms`、抽屉/面板 `280ms`、大区氛围色 `420ms`；**只对 `transform` 和 `opacity` 做 GPU 合成动画**；兼容 `prefers-reduced-motion`。
2. **前端安全铁律（防 XSS 网页脚本注入）**：
   - 所有来自后端、大模型、外部 Wiki 编译器或用户输入的内容（编年史标题/摘要、微型剧场台词、私密日记、角色名、暗线、待办、日志消息与报错堆栈），在渲染到 DOM 时**严禁未转义直接拼进 `innerHTML`**，必须统一使用 `textContent` 或严格的 `escapeHtml()` 转义函数，彻底防止恶意脚本在 AstrBot 管理后台执行。
3. **防排版错位红线**：
   - 所有 Flex/Grid 子项强制 `min-width: 0`；中英文长文本与标签强制 `overflow-wrap: anywhere`；按钮/徽章 `white-space: nowrap`；严格遵循 `8px` 间距网格；
   - 在 **1440px 桌面 / 1024px 笔记本 / 390px 手机竖屏** 三档视口与浅深双主题下逐一实测验收，尽量消除重叠、截断与横向溢出滚动条。
4. **零构建秒开性能**：无外部 CDN、无 npm 构建步骤，首屏呈现优雅骨架屏（Skeleton）；所有提交按钮带防连点锁定；错误用底部中文 Toast 提示（禁用浏览器原生 `alert`）。
