# M1.4 · 安全本地素材托管

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.4 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | 无硬依赖；与 [M1.1 模型与契约](../01-models-and-contracts/README.md) 对齐 `asset://` 引用 |
| 并行属性 | 独立实现，可首批并行；上传/读取签名提前给 [M1.5 控制台服务](../05-console-service/README.md) |
| 建议 GitHub Issue / Labels / 分支 | `M1.4 实现头像和地图素材的安全上传读取` / `module:m1`、`area:assets` / `feat/m1-assets` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二、四节和第六节 §2：跨平台路径和 Bridge 素材交互。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第二节、第五节 §4：头像/底图引用、安全校验；[API 契约](../../../arch/03_API_CONTRACT.md)第二节 §2：上传、读取；[会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

前置依赖代码：无硬依赖；宿主负责传入数据目录，不引入宿主 HTTP 对象。

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 素材管理器 | `../../../../kernel/assets.py` | `kernel/assets.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
以 AGENTS.md 为先实施 M1.4。按 docs/arch/01～03 的素材条款及 05 的全局调度与验收准则，只写 kernel/assets.py；共享回归须用户批准并指定负责人。由外部注入数据目录，不改薄壳、控制台或前端。先校验安全文件名和 Base64 上界，再解码校验真实字节与 Magic Bytes，严格限制读写在素材目录内；按契约返回 asset:// 和 data_url。给安全检查顺序与体积边界写详细中文注释；用临时目录验证正反例。
```

## 4. 详细功能规格与防踩坑红线

- 外部注入插件数据目录，在其下推导 `assets/`；不得硬编码主机路径、以输入文件名替换数据根目录或暴露完整磁盘路径。文件名只允许安全字符，上传与读取均拒绝绝对路径、目录分隔符、`../` 等越界输入，解析后的实际读写目标必须留在素材根内。
- 只允许 `png/jpg/jpeg/webp`；不信任客户端 `mime_type`、扩展名或 Base64 的自报内容，要求与真实文件头一致：PNG `\x89PNG\r\n\x1a\n`，JPEG `\xff\xd8\xff`，WebP `RIFF....WEBP`。拒绝无效 Base64、伪装文件与不支持的格式。
- **5MB 上限约束 Base64 解码后真实字节**，等于上限可接受；解码前拒绝超长 Base64，防止输入内存放大。反代请求体建议允许至少 10MB（5MB 编码后约 6.7MB，目标主机既有配置 `100m`）；配置部署不在此任务内。
- `POST console/assets/upload` 接收 `{filename, mime_type, data_base64}`，返回 `{asset_name, asset_url: "asset://<asset_name>", size_bytes}`；`GET console/assets/get` 接受 Query `name`，返回 `{filename, mime_type, data_url}`。供 Bridge SDK 带鉴权读取及前端内存缓存，不另开静态文件服务。`avatar_url` / `background_image_url` 记录 `asset://<asset_name>`，不存本地绝对路径或把 `data_url` 塞进剧情状态。

## 5. 完成定义与验收标准（DoD）

- [ ] 临时目录验证 png/jpg/jpeg/webp 正例，上传与读取字段、内容、MIME 和 `asset://` 引用一致。
- [ ] 验证合法 5MB、解码后越界、解码前超长、损坏 Base64、扩展名或 MIME 与魔数不符、未支持格式；失败不残留文件。
- [ ] 验证读写双方拒绝路径穿越、绝对路径及根目录之外目标，不暴露真实磁盘路径；未知素材走可读错误。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

可与 M1.1 并行合并；先完成素材服务再合 M1.5 的 API 聚合。推送前交用户审阅确认，PR 附离线边界检查结果与合并顺序，不附内部审阅文本。
