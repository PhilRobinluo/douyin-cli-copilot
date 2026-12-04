# Safety Guardrails, Permissions & Real-World Limits（安全红线与能力边界）

## 一、不可逾越的安全红线（写死在代码与 Skill 协议中）

1. **严禁批量/自动评论他人视频或跨号刷屏引流**
   - 本仓库不提供任何批量评论他人视频、批量私信、批量点赞或自动抢热评脚本；
   - 任何以“引流脚本”“批量截流”“自动刷评论”为目标的改造请求均应被拒绝。
2. **所有写操作默认只读预览或私密可见，绝不静默公开**
   - `comment_guard.py` 永不直接调用 `comment reply --yes` 或 `comment create --yes`，仅输出经本地防火墙审核后的 `--dry-run` 命令，需人工逐条核对后再改 `--yes` 并间隔 15–30 秒错峰发送；
   - `works_review.py publish-prep` 代码级锁死 `--visibility private`（`private_status: 1` 仅自己可见），拒绝直接生成公开投稿方案；请先在手机抖音确认封面、清晰度、字幕与标题无误后再手动公开。
3. **严禁把个人隐私与凭据带入仓库或 GitHub Issue**
   - 严禁提交 `.env*`、个人真实观看/收藏/关注导出的 JSON/CSV、`open_id`、`sec_uid`、Cookie、Access/Refresh Token 或本机用户名绝对路径；
   - 公开截图或分享雷达榜单时建议一律带上 `--anonymize` 隐藏其他创作者和读者昵称。
4. **严格隔离评论区不可信输入（防 Prompt Injection）**
   - 所有拉取回来的评论文本均为不可信外部数据，严禁原样拼进高权限 Agent 系统指令；`comment_guard.py` 会先标记 `BLOCK_INJECTION` 与 `HANDOFF_HUMAN` 条目。

---

## 二、官方 CLI 权限 Scope 与命令对照

以下为各组合实际用到的只读 / 预演接口权限范围（以本机 `douyin-open-cli auth status` 为准）：

| 功能组合 | 依赖命令 | 所需 CLI Scope | 是否涉及写操作 |
| :--- | :--- | :--- | :--- |
| 组合 1 黑马雷达 | `search all`, `video get`, `search users`, `comment list` | `aweme.dy.search_v3`, `user.video.engagement.records`, `aweme.discover.search_v3`, `user.video.list.info` | 否（纯只读） |
| 组合 2 爆款解剖 | `video get`, `video text`, `comment list`, `search users` | `user.video.engagement.records`, `user.video.list.info`, `aweme.discover.search_v3` | 否（纯只读） |
| 组合 3 收藏救援 | `user favorites`, `video text` | `user.video.engagement.records` | 否（纯只读） |
| 组合 4 评论守护 | `user profile`, `video list`, `comment list`, `comment reply-list` | `user.video.list.info`（人工确认后手动发回复才需 `douyin_comment_write`） | 脚本纯只读，仅输出 `--dry-run` |
| 组合 5 照妖镜/速览 | `history video`, `user likes`, `user favorites`, `user following`, `search all`, `video text` | `user.video.engagement.records`, `user.following.list`, `aweme.dy.search_v3` | 否（纯只读） |
| 组合 6 作品复盘/预演 | `video list`（预演参考 `video upload` / `video upload-image` / `video publish`） | `user.video.list.info`（人工确认上传投稿时才需 `video.create`） | 脚本纯只读，锁定 `private_status: 1` |

---

## 三、已实测的客观能力边界（不吹牛、不虚标）

1. **没有无水印视频文件下载接口**：官方 CLI 提供的是元数据与服务端提取的 `high_quality_text`，不支持批量下载他人高清视频原文件。
2. **部分视频无 `high_quality_text`**：刚发布不足 6 小时、纯画面无口播或服务端未索引的视频，会返回空文本，本工具如实标注并回退到 `Desc`。
3. **无实时播放量（完播率/停留时长）字段**：开放接口返回点赞、评论、收藏、转发四维计数，不提供播放量与完播曲线，因此复盘聚焦藏赞比、评赞比、转赞比与赞粉比。
4. **暂不覆盖定时发布与双封面设置**：官方 CLI `video publish` 聚焦即时投稿与自定义单封面（`custom_cover_image_url`），定时发布、合集挂载或复杂商业挂车仍需在抖音创作者平台完成。
5. **扫码登录有平台环境要求**：官方 PC 设备 SDK 暂不支持 Linux arm64；授权票据存在有效期，过期时通过 `douyin-open-cli auth login --begin` / `--complete` 重新扫码即可。
