# Experience & Field Lessons（真机实测避坑手册）

> 开工前必读。本文件持续沉淀 `douyin-open-cli` 真实接口行为、游标单位差异与防踩坑规则。所有条目均已脱敏，不含任何个人隐私或私密数据。

## 一、分页游标与时间单位差异（高频踩坑 TOP 1）

官方 CLI 不同端点的时间轴单位**不统一**，严禁把一套游标换算逻辑直接套用到其他接口：

| 命令 | `Cursor` / `--max-time` / 起止时间单位 | 位数特征 | 翻页铁律 |
| :--- | :--- | :--- | :--- |
| `user favorites` | **微秒 (Unix microseconds)** | 16 位 | 必须把响应返回的 `Cursor` 原样传给下一页 `--max-time`，绝不可当毫秒使用 |
| `history video` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 与 `ItemDateMap` 均为 13 位毫秒 |
| `video list` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 为 13 位毫秒；下界 `--min-time` 保持不变 |
| `user likes` | **毫秒 (Unix milliseconds)** | 13 位 | `Cursor` 与 `ItemTimeMap` 均为 13 位毫秒 |
| `user following` | **秒 (Unix seconds)** | 10 位 | `Cursor` 与 `CreateTimeList` 均为 10 位秒，不可套用毫秒逻辑 |
| `history search` | **秒 (Unix seconds)** | 10 位 | `--start-time` / `--end-time` 均为秒级时间戳 |
| `history live` | **整型游标 `AfterCursor`** | 非负 int64 | 每页上限 20 条，按服务端返回游标串行翻页 |
| 作品 `CreateTime` / 评论 `create_time` | **秒 (Unix seconds)** | 10 位 | 用于展示发布时间时按 Unix 秒解析 |

## 二、接口实测行为与应对策略

### 1. 搜索作品优先用 `search all`（支持 `--duration`），图文用 `search image-text`
- 实测 `search video` 在部分关键词或短时间窗下容易返回空列表或字段不齐；
- 推荐视频统一使用 `search all --keyword <词> --publish-time <0|1|7|180> --sort-type <0|1|2> [--duration 0|1~5|5~10000]`，过滤掉直播卡片后批量调 `video get`（<=20/批）补齐完整四维互动；
- 图文赛道使用 `search image-text --keyword <词> --sort-type <0|1|2>`（返回数组在 `data` 字段，不支持发布时间或时长筛选）。

### 2. 响应包装结构不一致：列表字段名与评论双层包体
- `user favorites` 的作品列表在 `data.data.Items`；
- `video list` / `user likes` / `history video` 的作品列表在 `data.data.AwemeList`；
- `comment list` 与 `comment reply-list` 多了一层 `data.result.data.comments`（同时附带 `data.http_responses`）；
- `ItemInfo.StatisticsInfo` 中收藏数字段名是 `CollectCount`（无 `I64` 后缀），而点赞/评论/转发为 `DiggCountI64` / `CommentCountI64` / `ShareCountI64`；
- `RelatedUserInfo` 可能包含多个相关用户条目，识别真实作者必须用 `ItemInfo.BaseInfo.OpenUserId == BaseInfo.OpenId` 精确匹配。

### 3. 评论区防重复回复：发送前必须核查 `comment reply-list`
- 仅凭一级评论列表无法确认作者是否已回复过该读者（部分返回条目甚至会省略 `reply_comment_total`）；
- 在生成回复建议前，必须调用 `comment reply-list --video-id <ID> --comment-id <CID>`，比对子回复里的 `user.open_uid` 与 `user profile` 返回的本人 `OpenUid`；若身份读取失败或某条核查报错，必须显式告警，绝不静默标成 `SAFE`。

### 4. 新发布视频 (< 6 小时) `video text` 可能返回空
- `video text` / `video parse` 依赖服务端异步提取的 `high_quality_text`；
- 刚发布不到 6 小时的视频、纯画面无口播视频或部分图文可能返回空字符串 `""`。脚本必须如实标注并回退展示原始文案 `Desc`，绝不编造口播内容。

### 5. 视频上传 120 秒超时 & 自建 Agent ZIP 20 MiB 上限
- `douyin-open-cli video upload` 存在约 120 秒单次上传超时，建议投稿前将成片压制至 **30–60 MB**（1080p H.264 6–10 Mbps），分三步独立执行；若某一步超时或 `WRITE_OUTCOME_UNKNOWN`，必须先查 `video list` 核对，严禁自动重试导致重复投稿。
- `high-code-avatar code upload` 上传自建场景 Agent 代码包硬上限为 **20 MiB**（20,971,520 字节，Base64 上限 27,962,028 字节），且必须先确认不包含 `.env`、私钥或硬编码 API Key，等 `high-code-avatar publish status` 达到 `Publish.Status=DEPLOYED` 后才能把场景切到外部运行时。

### 6. 扫码授权票据 24 小时有效期与精准排错
- `douyin-open-cli` 扫码登录后 Access Token 约 24 小时到期，但只要已覆盖当前任务 scope，业务命令会在发包前自动尝试用 Refresh Token 续期；
- 遇到一般参数错误、空列表或无关分身 scope 缺失时，**不要**盲目 `auth logout`；先跑 `python3 scripts/dy.py doctor` 精准诊断，仅当明确 `AUTH_REQUIRED` 或当前任务缺 scope 时再走 `auth login --begin` / `--complete` 非阻塞扫码流。

### 7. 官方 24h 自动升级（`stderr`）与 Windows 平台差异
- 官方 CLI 每 24 小时会在普通命令执行时触发自动更新检测：macOS/Linux 会把升级日志打在 `stderr`、业务 JSON 仍保持在 `stdout`，脚本解析必须优先从 `stdout` 提取 JSON，不可把带提示的 `stderr` 误判为报错；
- **Windows 暂不支持 `douyin-open-cli self update`**，升级需重跑官方 `install.ps1 -Force -AddToPath`；PowerShell 写 `--data @FILE` JSON 或 `--text-file` 必须用**无 BOM 的 UTF-8**；
- 调用 `gh` CLI 时必须设置 `GH_PROMPT_DISABLED=1` 与 `GH_TELEMETRY=false`，超时限制 15 秒内；用户本地追加的避坑经验写入 `~/.local/state/douyin-cli-copilot/local-lessons.md`，避免弄脏 Git 仓库导致后续 `git pull --ff-only` 冲突。

### 8. 进程冷启动耗时、并发与本地缓存边界
- 单次调用 `douyin-open-cli` 会初始化 PC 设备 SDK，冷启动通常耗时 3–6 秒；
- 分页游标请求必须严格**串行**，但互相独立的只读反查（批量 `search users`、`video text`、`comment list`、`comment reply-list`、多端点行为拉取）统一用 `dy_common.parallel_map`（3–4 线程）+ 15 分钟本地 TTL 缓存，可将端到端耗时压缩 3–5 倍。
