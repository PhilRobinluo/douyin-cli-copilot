# Experience & Field Lessons（真机实测避坑手册）

> 开工前必读。本文件持续沉淀 `douyin-open-cli` 真实接口行为、游标单位差异与防踩坑规则。所有条目均已脱敏，不含任何个人隐私或私密数据。

## 一、分页游标与时间单位差异（高频踩坑 TOP 1）

官方 CLI 不同端点的时间轴单位**不统一**，严禁把一套游标换算逻辑直接套用到其他接口：

| 命令 | `Cursor` / `--max-time` 单位 | 位数特征 | 翻页铁律 |
| :--- | :--- | :--- | :--- |
| `user favorites` | **微秒 (Unix microseconds)** | 16 位 | 必须把响应返回的 `Cursor` 原样传给下一页 `--max-time`，绝不可当毫秒使用 |
| `history video` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 与 `ItemDateMap` 均为 13 位毫秒 |
| `video list` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 为 13 位毫秒；下界 `--min-time` 保持不变 |
| `user likes` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 与 `ItemTimeMap` 均为 13 位毫秒 |
| `user following` | **秒 (Unix seconds)** | 10 位 | `Cursor` 与 `CreateTimeList` 均为 10 位秒，不可套用毫秒逻辑 |
| `history search` | **秒 (Unix seconds)** | 10 位 | `--start-time` / `--end-time` 均为秒级时间戳 |
| 作品 `CreateTime` / 评论 `create_time` | **秒 (Unix seconds)** | 10 位 | 用于展示发布时间时按 Unix 秒解析 |

## 二、接口实测行为与应对策略

### 1. 搜索作品优先用 `search all`，避免单独依赖 `search video`
- 实测 `search video` 在部分关键词或短时间窗下容易返回空列表或字段不齐；
- 推荐统一使用 `search all --keyword <词> --publish-time <0|1|7|180> --sort-type <0|1|2>`，按实际返回项的 `aweme_info` 过滤掉直播卡片，再批量调 `video get --data '{"VideoIds":[...]}'`（每批最多 20 条）补全完整四维互动（点赞、评论、收藏、转发）。

### 2. 响应包装结构不一致：列表字段名与评论双层包体
- `user favorites` 的作品列表在 `data.data.Items`；
- `video list` / `user likes` / `history video` 的作品列表在 `data.data.AwemeList`；
- `comment list` 与 `comment reply-list` 多了一层 `data.result.data.comments`（同时附带 `data.http_responses`）；
- `ItemInfo.StatisticsInfo` 中收藏数字段名是 `CollectCount`（无 `I64` 后缀），而点赞/评论/转发为 `DiggCountI64` / `CommentCountI64` / `ShareCountI64`；
- `RelatedUserInfo` 可能包含多个相关用户条目，识别真实作者必须用 `ItemInfo.BaseInfo.OpenUserId == BaseInfo.OpenId` 精确匹配。

### 3. 评论区防重复回复：发送前必须核查 `comment reply-list`
- 仅凭一级评论列表无法确认作者是否已回复过该读者（部分返回条目甚至会省略 `reply_comment_total`）；
- 在生成回复建议前，必须调用 `comment reply-list --video-id <ID> --comment-id <CID>`，比对子回复里的 `user.open_uid` 与 `user profile` 返回的本人 `OpenUid`，命中的自动跳过。

### 4. 新发布视频 (< 6 小时) `video text` 可能返回空
- `video text` / `video parse` 依赖服务端异步提取的 `high_quality_text`；
- 刚发布不到 6 小时的视频、纯画面无口播视频或部分图文可能返回空字符串 `""`。脚本必须明确说明“暂无服务端提取文本”并回退展示原始文案 `Desc`，绝不编造口播内容。

### 5. 视频上传 120 秒超时限制与压缩建议
- `douyin-open-cli video upload` 存在约 120 秒单次上传超时，大体积 4K 原片极易超时中断；
- 建议投稿前将成片压制至 **30–60 MB**（1080p H.264 码率 6–10 Mbps），并分三步独立执行：上传视频拿到加密 `video_id` → 上传封面图拿到 `image_id` → 带 `private_status: 1` 私密预演投稿；若某一步超时或状态不明，必须先查 `video list` 核对，严禁自动重试导致重复发布。

### 6. 扫码授权票据 24 小时有效期与精准排错
- `douyin-open-cli` 扫码登录后 Access Token 存在有效期（约 24 小时，过期前自动尝试用 Refresh Token 续期）；
- 遇到一般参数错误、空列表或单个接口无权时，**不要**盲目 `auth logout` 或反复重登；应先运行 `douyin-open-cli auth status` 核查 `logged_in`、`expires_at` 与 `missing_scopes`，仅当确认 `AUTH_REQUIRED` 或确实缺少当前任务必要 scope 时才走 `auth login --begin` / `--complete` 非阻塞扫码流。

### 7. Windows 跨平台与 `gh` CLI 防黑框
- Windows PowerShell 写 `--data @FILE` JSON 时必须使用**无 BOM 的 UTF-8**（PowerShell 5.1 的 `Set-Content -Encoding UTF8` 会写入 BOM 导致解析报错）；
- 调用 `gh` CLI 做 Star 状态探测时必须设置 `GH_PROMPT_DISABLED=1` 与 `GH_TELEMETRY=false`，超时限制在 15 秒内，防止阻塞交互或触发 `gh 2.91+` 遥测子进程闪框。

### 8. 进程冷启动耗时与只读并发边界
- 单次调用 `douyin-open-cli` 会初始化 PC 设备 SDK，冷启动通常耗时 3–6 秒；
- 分页游标请求必须严格**串行**，但互相独立的只读反查（如批量 `search users` 反查粉丝数与 Top N 作品的 `comment list`）可用 3–4 线程并发执行，可将黑马雷达总耗时压缩 3 倍以上。

