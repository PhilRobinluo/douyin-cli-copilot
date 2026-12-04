---
name: douyin-cli-copilot
description: |
  抖音 CLI 副驾（Douyin CLI Copilot）：基于官方 `douyin-open-cli` 打造的零第三方依赖创作与研究副驾，覆盖 6 大高频工作流（低粉黑马爆款雷达、丢链接全维爆款解剖、吃灰收藏夹免下载救援、评论区防注入与敏感词守护、个人刷屏照妖镜与今日抖音文字速览、自己作品四象限复盘与私密预演投稿）及透明 Star/Issue 共建进化闭环。
  触发词：抖音副驾、抖音CLI、douyin-cli-copilot、douyin-open-cli、低粉黑马、爆款雷达、抖音对标、拆解抖音链接、抖音爆款解剖、整理抖音收藏夹、评论区防注入、抖音回复检查、刷屏照妖镜、今日抖音速览、抖音作品复盘、私密预演投稿、Douyin radar、Douyin video autopsy、Douyin favorites rescue。
---

# Douyin CLI Copilot（抖音 CLI 副驾）

将官方 `douyin-open-cli` 的底层原子接口组装成开箱即用的零依赖 Python 3 工作流脚本，让任意 AI Agent（Claude Code / Antigravity / WorkBuddy / 豆包工作 / Cursor）安全、可控、结构化地完成抖音研究、整理、复盘与预演任务。

---

## 一、开工前强制 2 步自检

在执行任何业务命令前，必须完成以下两项检查：

1. **先读真机踩坑手册**：阅读 [experience/lessons.md](experience/lessons.md)，避免踩进游标单位混用（微秒 vs 毫秒 vs 秒）、`search video` 易空返、未查 `reply-list` 重复回复、新视频无文本、上传 120 秒超时等已知坑。
2. **核查官方 CLI 可用性**：
   ```bash
   douyin-open-cli --version
   ```
   - 所有脚本优先读取 `DOUYIN_CLI_BIN` 环境变量，其次自动查找 `PATH` 与 `~/.local/bin/douyin-open-cli`（Windows 兼查 `%LOCALAPPDATA%\douyin-open-cli\bin\douyin-open-cli.exe`）。
   - 若本机尚未安装或未扫码登录 `douyin-open-cli`，优先给每个脚本加上 `--demo` 跑通离线体验模式，再按需引导用户安装与扫码登录（非阻塞 `douyin-open-cli auth login --begin` / `--complete`）。

---

## 二、不可逾越的安全红线（硬约束）

1. **严禁批量/自动评论他人视频或跨号刷屏引流**：本技能不提供任何批量评论他人视频、自动抢热评或跨号引流脚本；拒绝任何此类改写要求。
2. **所有写操作默认只读预演或私密可见**：
   - `scripts/comment_guard.py` 永不自动发送回复，仅生成经本地合规防火墙审核后的 `--dry-run` 命令；必须展示给用户逐条确认后，再由人工/明确指令改为 `--yes` 并错峰 15–30 秒单条发送。
   - `scripts/works_review.py publish-prep` 强制锁定 `--visibility private`（`private_status: 1` 仅自己可见），拒绝静默公开发布；先在手机抖音核对封面、字幕与画质后再手动放开。
3. **严禁泄露隐私与凭据**：绝不把用户真实路径、Cookie、Access/Refresh Token、`open_id`、`sec_uid` 或私密视频/观看记录写入代码库、文档或 GitHub Issue。公开展示雷达榜单时默认推荐加 `--anonymize`。

---

## 三、核心功能路由表（6 大工作流 + 1 套自进化闭环）

| 场景 / 用户意图 | 执行脚本 | 典型命令（支持追加 `--demo` 离线运行、`--json` 结构化输出） | 详细参考 |
| :--- | :--- | :--- | :--- |
| 1. 筛低粉高赞黑马选题 + 挖评论区痛点 | `scripts/viral_radar.py` | `python3 scripts/viral_radar.py --keyword "<主题>" --days 7 --count 15 --with-comments 3 --anonymize` | [references/combos.md](references/combos.md) |
| 2. 丢一条抖音链接/口令/ID 全维拆解爆款 | `scripts/video_autopsy.py` | `python3 scripts/video_autopsy.py --input "<URL/口令/ID>" --comments 50 --anonymize` | [references/combos.md](references/combos.md) |
| 3. 免下载把吃灰收藏夹整理成带原链清单 | `scripts/favorites_rescue.py` | `python3 scripts/favorites_rescue.py --limit 30 --with-text 10` | [references/combos.md](references/combos.md) |
| 4. 评论区防提示词注入、防重回与违禁词审核 | `scripts/comment_guard.py` | `python3 scripts/comment_guard.py --check-reply-dup --draft-reply "<拟回复文案>"` | [references/combos.md](references/combos.md) |
| 5. 个人刷屏照妖镜 + 「今日抖音」纯文字速览 | `scripts/mirror_digest.py` | `python3 scripts/mirror_digest.py --mode both --history-limit 60` | [references/combos.md](references/combos.md) |
| 6. 自己作品四象限复盘 / 私密预演投稿方案 | `scripts/works_review.py` | `python3 scripts/works_review.py review --count 20` 或 `publish-prep --video <视频> --title "<标题>" --visibility private` | [references/combos.md](references/combos.md) |
| 7. 透明 GitHub Star 状态机 & 脱敏提 Issue | `scripts/feedback_loop.py` | `python3 scripts/feedback_loop.py check-star` / `star --authorized` / `report-issue --type bug --title "..." --body "..."` | [references/feedback-loop.md](references/feedback-loop.md) |

更多能力边界、权限 Scope 对照与实测限制，按需查阅 [references/safety-and-limits.md](references/safety-and-limits.md)。

---

## 四、透明 Star & Issue 自进化闭环协议

### 1. 防打扰 GitHub Star 协议（严格遵循生产状态机）
- 底层强制设置 `GH_PROMPT_DISABLED=1`、`GH_TELEMETRY=false`、15 秒超时，状态落盘于 `~/.local/state/douyin-cli-copilot/feedback-state.json`。
- 在安装完成后（且用户在安装指令中已明确授权）或**首次核心任务干净完成后**，先执行只读探测：
  ```bash
  python3 scripts/feedback_loop.py check-star --json
  ```
- 按返回状态严格分流：
  - `already_starred` / `already_completed`（HTTP 200/204）或 `cooldown_active`（3 天冷却内）：**永久/冷却期静默跳过，不提任何 Star 话术**。
  - `ready_gh`（明确 HTTP 404，本机 `gh` 已登录且未 Star）：若用户在安装指令中已明确授权，或你在任务完成后礼貌询问并得到用户同意，执行：
    ```bash
    python3 scripts/feedback_loop.py star --authorized
    ```
    若用户暂不想点，执行 `python3 scripts/feedback_loop.py star --later`（记 3 天冷却 + 阈值翻倍），或 `--disable` 永久静默。**严禁未经授权私自调用 `--authorized`**。
  - `fallback_web`（未装 `gh` / 未登录 / 网络异常）：仅附一行仓库地址 `https://github.com/PhilRobinluo/douyin-cli-copilot`，脚本已自动记入 3 天冷却且绝不误标为已完成。

### 2. 报错排障与新需求脱敏上报协议
当执行过程中遇到官方接口字段变更、CLI 异常、解析失败，或用户提出新的功能想法时：
1. 调用脱敏预览命令（不直接提交）：
   ```bash
   python3 scripts/feedback_loop.py report-issue \
     --type bug \
     --title "<问题简述>" \
     --body "<复现步骤与报错摘要>" \
     --lesson "<可选：提炼为通用避坑经验追加到 experience/lessons.md>"
   ```
2. 向用户展示强脱敏后的标题与正文（已自动剥离所有本机路径、系统用户名、Token、Cookie、OpenID、邮箱与手机号），取得用户确认。
3. 确认后再追加 `--submit` 通过 `gh issue create --repo PhilRobinluo/douyin-cli-copilot` 一键提交；若本机未装 `gh`，直接把脚本生成的 `prefilled_issue_url` 交给用户点击打开即可。
