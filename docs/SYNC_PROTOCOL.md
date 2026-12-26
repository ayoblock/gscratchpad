# 桌面端 WebDAV 同步协议

## 1. 同步域与配置

- 同步域：用户选定的**本地目录**（无限递归含全部子目录；任意层级以 `.` 开头的文件/目录整枝跳过，`.conflict-` 副本不参与同步）↔ WebDAV 配置 `root`（可空），同名相对路径递归镜像；删除传播后自动清理两侧空目录（本地空目录移除，远端 DELETE 集合）。
- 设置项存在 `meta.webdav`（JSON）：`server_url`、`root`、`username`、`password`（AES-256-GCM 密文）、`sync_dir`、`policy`、`scheme=AES-256-GCM`。
- 口令加密：密钥文件 `<数据目录>/.secret.key`（32 字节，权限 0600），密文格式 `base64(iv):base64(ciphertext)`。
- 触发方式：手动——设置对话框「保存并同步」、工具栏「立即同步」或命令菜单「立即同步」；无自动定时同步、无整库 zip 云备份/恢复。

## 2. 传输层（`dav_client.py`）

标准库 `urllib`，Basic Auth，20s 超时。方法：

| 方法 | 用途 |
| --- | --- |
| `PROPFIND` Depth 0 / 1 | `probe` / `stat` / `list`，解析 `displayname`、`getcontentlength`、`getlastmodified`、`getetag`、`resourcetype` |
| `GET` | 拉取文件内容 |
| `PUT` | 上传；带 `If-Match` 做乐观并发，HTTP 412 → `WebDavConflictException`；HTTP 409 先 `ensure_parents` 再重试 |
| `MKCOL` | 创建父目录（405 已存在忽略） |
| `MOVE` / `DELETE` | 移动 / 删除 |

## 3. 三态基线与判等（`dav_sync.py`）

基线存 SQLite `sync_state` 表（每文件名一行），字段：`base_etag`、`base_local_hash`、`base_local_size`、`base_local_mtime`、`base_remote_size`、`base_remote_mtime`、`last_sync_at`、`last_action`、`local_uri`。

- **ETag 三态**：`base` 记录上次同步完成时两端的样子；远端 ETag 与 `base_etag` 不同即远端变更；无 ETag 时退化为 size / mtime（容差 2s）。
- **本地快筛**：`size` 与 `mtime(ms)` 均未变且距上次同步 > 2s，则判本地未变，跳过哈希。
- **内容判等**：SHA-256 前 32 位 hex；双端都改但哈希相同则视为已收敛，不产生冲突。
- **`.conflict-` 副本与点开头文件不参与同步**。

## 4. 同步分支处理

| 本地 | 远端 | 处理 |
| --- | --- | --- |
| 有 | 有 | 仅一端变 → 推/拉；两端都变且哈希相同 → 收敛；否则按冲突策略 |
| 有 | 无 | 无基线 → 上传；基线有远端且本地未变 → 删本地（传播删除）；本地也变 → 上传并计冲突 |
| 无 | 有 | 无基线 → 下拉；基线有远端且远端未变 → 删远端（传播删除）；远端也变 → 下拉并计冲突 |
| 无 | 无 | 清基线 |

冲突策略：`KEEP_BOTH`（默认，本地副本写 `.conflict-<时间戳><ext>` 并上传，远端版本落到本地；副本与原文件同目录）、`REMOTE_WINS`、`LOCAL_WINS`。

## 5. 编解码（`dav_codec.py`）

BOM（UTF-8 / UTF-16LE / UTF-16BE）优先，严格 UTF-8，失败回退 GB18030；解码统一成 `\n`，编码按原始换行符回写，避免整篇 diff。

## 6. 测试

- `tests/test_dav_sync.py`：内存 Fake WebDAV 端点，覆盖推拉/增量/三种冲突策略/双向删除/XML 解析/编解码/口令加密与配置持久化。
- `tests/test_dav_gui.py`：离线 GUI 冒烟，覆盖动作注册、旧动作缺席、设置对话框字段、AES-256-GCM 配置保存与 `sync_state` 表。
