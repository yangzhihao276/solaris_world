# M6.2 · 交互地图与态势

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行启动 M6；若仅依 `03`/`04` 契约提前做 Mock，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 分派与联调 | 使用外壳提供的 `api`、`store` 和 `toast`，联调地图主干接口和导演空投 |

## 2. 引用材料与路径清单

阅读 [总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)、[地图 API](../../../arch/03_API_CONTRACT.md#3-版本地图与图片)和 [UI 规范](../../../arch/04_UI_SPEC.md)。

| 文件 | 职责 |
|---|---|
| `views/world_console/js/map_model.js` | 投影、瓦片和叠加层筛选、搜索与路线分段 |
| `views/world_console/js/map_view.js`、`views/world_console/styles/map.css` | 地图画布、图片加载、工具栏、信标详情与交互 |
| `views/world_console/js/api.js`、`views/world_console/js/store.js` | Bridge 地图图片读取、Blob 与状态同步 |

## 3. 投影与视图

`GET console/map/catalog` 提供版本状态、分区、信标、地名、显式边、拼接参数和稀疏图片索引。信标与地名优先使用 `stitched_x/stitched_y`。需要从世界坐标换算时，使用 `(x / world_per_tile + 1) × tile_px + offset_x - origin_x` 与 `y / world_per_tile × tile_px + offset_y - origin_y`，偏移来自场景，原点来自画布。镜头缩放和平移在该像素坐标上进行。

- **主地图**按视口截取多级稀疏瓦片，地名显示层级随缩放变化。独立面板使用场景的 `panel_canvas_box_px` 作为边界，按 `state_id` 筛选叠加层和信标。
- **叠加层**按目录的 `box` 绘制。地表层按 `default_on` 显示，楼层与反重力层可通过工具栏筛选，也可选择全部。信标、地名、路线和图片共享坐标基准。
- **图片加载**通过 `GET console/map/image` Bridge 查找只读瓦片与叠加层并生成 Blob URL。宿主还提供 `GET console/map/tiles/*` 和 `GET console/map/overlays/*` 的二进制接口。面板控制可见图片加载并发，并在卸载时释放图片引用及监听器。

## 4. 信标详情与旅行

工具栏支持搜索信标 ID、名称、地名或分区，并提供分区跳转和定位玩家。详情展示信标的类别、场景层级、重力、说明和当前停留角色。玩家当前位置、家园和安全点使用标记区分。

选择目的地后，`GET console/map/route` 使用 `origin_id` 和 `destination_id` 读取预览。路线显示总世界分钟数、地图版本、可点击的分段及普通路径、中枢互传、换层的不同线型。跨独立面板的路线按各自的投影显示。点击「移动至此」向 `POST console/player/move` 发送 `{location_id}`，由同一次提交更新玩家位置、世界钟和在场角色，并显示行程耗时。导演卡带启用时，信标详情可通过 `POST console/mod/director/god_drop` 提交空投。

## 5. 验收清单

- [ ] 核对投影、稀疏瓦片层级和视口、独立面板、楼层与反重力筛选，以及搜索定位。
- [ ] 验证普通路线、中枢互传和换层预览，验证移动回包刷新时钟和在场角色，检查地图离线与版本变化的中文反馈。
- [ ] 运行 `node --test tests/test_world_console_map.mjs`。浏览器验收覆盖 1440 / 1024 / 390 px 和浅深主题，检查缩放、键盘、触屏、画布与详情布局。
