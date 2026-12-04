# Experience & Field Lessons（真机实测避坑手册 v2.1）

> 开工前必读。本文件持续沉淀 `douyin-open-cli` 真实接口行为、口径差异与防踩坑规则。所有条目均已脱敏，不含任何个人隐私。旧结论若被实测推翻，直接更新旧条目不留冲突。

## 一、分页游标与时间单位差异（高频踩坑 TOP 1）

| 命令 | `Cursor` / `--max-time` / 起止时间单位 | 位数特征 | 翻页与口径铁律 |
| :--- | :--- | :--- | :--- |
| `user favorites` | **微秒 (Unix microseconds)** | 16 位 | 原样透传 `Cursor` 给下一页 `--max-time`，绝不可当毫秒；列表返回全量收藏 |
| `history video` | **毫秒 (Unix milliseconds)** | 13 位 | 最多回看约 **30 天**，`Total` 常为 0，靠 `HasMore` 翻页；观看时间在 `ItemDateMap` |
| `video list` | **毫秒 (Unix milliseconds)** | 13 位 | 只列自己作品；无播放/完播/涨粉，增长需靠 `--track` 每日攒快照 |
| `user likes` | **毫秒 (Unix milliseconds)** | 13 位 | 列表返回全量喜欢，与近 30 天观看并列对比时须注明口径差异 |
| `user following` | **秒 (Unix seconds)** | 10 位 | `Cursor` 与 `CreateTimeList` 均为 10 位秒 |
| `history search` | **秒 (Unix seconds)** | 10 位 | **实测只返回 `encrypted_query` 加密串**，搜索明文不可读，仅可统计搜索次数与时段 |
| `history live` | **整型游标 `AfterCursor`** | 非负 int64 | 每页上限 20 条，按返回游标串行翻页 |
| 作品 `CreateTime` / 评论 `create_time` | **秒 (Unix seconds)** | 10 位 | 展示发布时间时按 Unix 秒解析 |

## 二、真机实测接口行为与应对策略

### 1. 搜索作品优先用 `search all`（支持 `--duration`），图文用 `search image-text`
- `search video` 在部分关键词或短时间窗下易返回空列表或字段不全；视频统一走 `search all --keyword <词> --publish-time <0|1|7|180> --sort-type <0|1|2> [--duration 0|1~5|5~10000]` + 批量 `video get`（<=20/批）。
- 只读搜索偶发 `REQUEST_TIMEOUT` 或 `PC device identity unavailable: DID and IID are required`，**只读命令重试 1 次即可恢复**（`dy_common.run_cli(..., retry_readonly=True)` 已内置），绝不要据此误判为登录失效。

### 2. 对标别人账号的官方边界与同名去重
- 官方 CLI **没有**列别人主页全量作品的命令，且 `search users --keyword <sec_uid>` 会报 `28001007 invalid keyword`。
- 纯 CLI 对标必须按昵称搜索（`account_radar.py`）：因为 `search users` 的 `uid` 与作品上的 `OpenUserId` 是两套 ID 且同名账号很多，必须用 `video get` 里的 `OpenUserId` 多数票聚焦主号，并在多候选时显式提示用户核对粉丝数与简介，同时声明统计口径是「高赞搜索样本中位数」。

### 3. `video text` 缺失文稿（`28001007`）与字数去链接
- 约 7–8 成公开视频有服务端提取的 `high_quality_text`（字幕 + 画面描述）；刚发布不足 6 小时或无口播视频会返回空字符串或直接报错 **`err_no=28001007 item_id not available`**。`dy_common.fetch_video_text_detail()` 已接住该错误并返回 `transcript_status: "missing"`，绝不崩脚本或编造文案。
- 长视频的 `high_quality_text` 里会夹带大量画面截图 URL（有时占掉一半字符），对外报告口播字数前必须用 `strip_transcript_urls()` 剔除链接。

### 4. 照妖镜跨时区与熬夜夜数校准
- 旅行跨时区用户若按电脑当前时区统计，会把高峰和凌晨算错；支持传入 `--tz-offsets tz.json`（`[["2026-11-21",-10],["2099-12-31",8]]`）按当时所在地重算。
- 凌晨 00-05 点观看常集中在 1–2 个晚上，必须同时统计 `late_night_count` 与 `late_night_nights`，避免把单晚刷屏误判为常态熬夜。

### 5. 上传写死 120 秒超时：按上行带宽动态估算
- `douyin-open-cli video upload` 硬编码 120 秒超时，无参数可改：上行 180 KB/s 时 40 MB 视频就会超时失败。`works_review.py publish-prep` 支持 `--upload-speed-kbps` 动态计算安全体积上限与预计耗时；超时或 `WRITE_OUTCOME_UNKNOWN` 后必须先查 `video list` 核对，严禁盲目重传。
- `high-code-avatar code upload` 上传自建场景 Agent 代码包硬上限 **20 MiB**（20,971,520 字节），`avatar_studio.py agent-check` 会强检体积、ZIP 完整性与包内密钥泄露。

### 6. AI 分身写操作的异步延迟与 502 回读原则
- 首次 `avatar create` 可能返回协议未确认错误，需先展示官方法律协议并获同意后执行 `avatar agreement confirm --agreed --yes`；创建后即使返回 `WRITE_OUTCOME_UNKNOWN`，也可先用 `high-code-avatar get` 检查 `Exists=true` 确认是否已建成，自动人设约 3 分钟可读。
- `avatar profile update` 存在十几分钟审核延迟，立刻回读仍是旧人设属正常现象，不要因此重复提交；`avatar biz activate` 偶发 HTTP 502 时，先回读 `avatar biz list` 确认未开通再重发；开通分身评论场景后仅处理**新评论**，不会补回历史旧评论。

### 7. 两层登录有效期、24h 自动升级与 Windows 兼容
- Access Token 约 6 小时到期后会由业务命令自动用续期票据续期，但单次扫码授权总有效期约 1 天，满 1 天后仍需按 `auth login --begin` / `--complete` 重新扫码；排错先跑 `dy.py doctor`，绝不盲目 `auth logout`。
- 普通命令每 24 小时会在 `stderr` 吐自动升级提示，`stdout` 保持合法 JSON；Windows 暂不支持 `self update`（重跑 `install.ps1 -Force -AddToPath`），且 PowerShell 写 JSON / 文本文件必须用无 BOM UTF-8；`dy_common.py` 已在启动时自动将 Windows `stdout`/`stderr` 重配为 UTF-8。
- 用户本地追加的经验与更新检查状态均写入 `~/.local/state/douyin-cli-copilot/`，永不弄脏 Git 工作区破坏 `git pull --ff-only`。
