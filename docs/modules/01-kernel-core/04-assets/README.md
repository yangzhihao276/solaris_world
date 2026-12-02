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
以 AGENTS.md 为先实施 M1.4。按 docs/arch/01～03 的素材条款及 05 的全局调度与验收准则，只写 kernel/assets.py；共享回归须用户批准并指定负责人。由外部注入数据目录，不改薄壳、控制台或前端。先校验安全文件名和 Base64 上界，再解码校验真实字节与 Magic Bytes，严格限制读写在素材目录内；按契约计算内容哈希、幂等存取并返回精确 DTO。给安全检查顺序、哈希冲突和体积边界写详细中文注释；用临时目录验证正反例。
```

## 4. 详细功能规格与防踩坑红线

- 外部注入插件数据目录，在其下推导 `assets/`；不得硬编码主机路径、以输入文件名替换数据根目录或暴露完整磁盘路径。文件名只允许安全字符，上传与读取均拒绝绝对路径、目录分隔符、`../` 等越界输入，解析后的实际读写目标必须留在素材根内。
- 只允许 `png/jpg/jpeg/webp`；不信任客户端 `mime_type`、扩展名或 Base64 的自报内容，要求与真实文件头一致：PNG `\x89PNG\r\n\x1a\n`，JPEG `\xff\xd8\xff`，WebP `RIFF....WEBP`。拒绝无效 Base64、伪装文件与不支持的格式。
- **5MB 上限约束 Base64 解码后真实字节**，等于上限可接受；解码前拒绝超长 Base64，防止输入内存放大。反代请求体建议允许至少 10MB（5MB 编码后约 6.7MB，目标主机既有配置 `100m`）；配置部署不在此任务内。
- `POST console/assets/upload` 接收必填 `{filename, mime_type, data_base64}`；`mime_type` 仅 `image/png`、`image/jpeg`、`image/webp`，`data_base64` 不带 `data:` 前缀。返回 `{asset_name, asset_url, content_hash, size_bytes}`，即 `asset_url="asset://<asset_name>"`、`content_hash` 为原始字节的全长小写 SHA-256 十六进制、`size_bytes` 为实际字节数。
- `asset_name` 用 `{sha256[:16]}.{ext}`，扩展名按实际格式归一化（JPEG 统一 `jpg`）。同内容上传幂等复用并返回已有 `asset_name`；相同短名称但完整哈希不同返回 `409 ASSET_HASH_COLLISION`，不得覆盖或改写既有 URL。非法文件名、Base64、体积、格式或魔数返回 `400 INVALID_ASSET`。
- `GET console/assets/get` 仅接收 Query `{name}`，值为 `asset_name`，拒绝 `asset://` 前缀、目录或路径分隔符。返回 `{filename, mime_type, content_hash, size_bytes, data_url}`，其中 `filename` 为请求的素材名，`data_url` 为 `data:<mime_type>;base64,...`；非法名称返回 `400 INVALID_ASSET_NAME`，合法名称无文件返回 `404 ASSET_NOT_FOUND`。
- 内容不可变，Bridge SDK 带鉴权读取，前端可缓存为 Blob，不另开静态服务。`avatar_url` / `background_image_url` 记录 `asset://<asset_name>`，不存本地绝对路径或把 `data_url` 塞进剧情状态。

## 5. 完成定义与验收标准（DoD）

- [ ] 临时目录验证 png/jpg/jpeg/webp 正例，逐字段核对两个 DTO、完整 `content_hash`、`size_bytes`、`data_url` 与 `asset://`；不同原始文件名上传相同内容复用既有名称，JPEG 统一 `jpg`。
- [ ] 注入短哈希碰撞，断言返回 `409 ASSET_HASH_COLLISION`，已有内容和 URL 不变。验证正好 5MB、解码后越界、解码前超长、损坏 Base64、格式不一致及未支持类型，失败不残留文件。
- [ ] 验证上传非法数据 `400 INVALID_ASSET`，读取非法名 `400 INVALID_ASSET_NAME`，合法名缺失 `404 ASSET_NOT_FOUND`；拒绝越界且不暴露真实路径。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

可与 M1.1 并行合并；先完成素材服务再合 M1.5 的 API 聚合。推送前交用户审阅确认，PR 附离线边界检查结果与合并顺序，不附内部审阅文本。
