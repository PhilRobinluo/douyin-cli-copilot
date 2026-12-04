# 6 大核心功能组合详表（Combos Reference）

所有脚本均位于 `scripts/`，纯 Python 3 标准库实现，零 `pip install`，均支持 `--demo`（读取 `data/demo-sample.json`）与 `--json`（便于上层 Agent 二次编排）。

---

## 组合 1：低粉黑马爆款雷达 + 评论区痛点挖掘（`scripts/viral_radar.py`）

- **底层 CLI 链路**：`search all` → 批量 `video get`（<=20/批）→ `search users` 反查粉丝数 → Top N 调 `comment list`
- **核心算法**：
  - `赞粉比 = 点赞数 / 作者粉丝数`（精准剔除靠几十万老粉躺赢的大号，锁定低粉破圈黑马）
  - `藏赞比 = 收藏数 / 点赞数`（>= 35% 标记高收藏干货）
  - 评论区自动筛出高频问句与痛点词（怎么/如何/请问/为什么/求/报错/区别等）
- **常用命令**：
  ```bash
  # 离线体验
  python3 scripts/viral_radar.py --demo

  # 真机实测（开启 --anonymize 适合直接截屏或发文章）
  python3 scripts/viral_radar.py --keyword "AI工作流" --days 7 --count 15 --with-comments 3 --anonymize
  ```

---

## 组合 2：丢链接全维爆款解剖（`scripts/video_autopsy.py`）

- **底层 CLI 链路**：URL/口令/短链 302 解析出数字 ID → `video get` → `search users` → `video text` → 分页 `comment list`
- **输出结构**：
  1. 四维互动与传播比值表（赞/藏/评/转 + 赞粉比/藏赞比/评赞比/转赞比）
  2. 传播机制诊断（破圈黑马 / 实用资料型 / 争议讨论型 / 社交裂变型）
  3. 原始文案 + 服务端提取的口播/内容文本（`high_quality_text`，若为空如实标注原因）
  4. 高赞 Top 评论 + 观众高频追问（可直接做成下一条拆解或答疑选题）
- **常用命令**：
  ```bash
  # 离线体验
  python3 scripts/video_autopsy.py --demo

  # 丢任意抖音链接、v.douyin.com 分享口令或 19 位数字 ID
  python3 scripts/video_autopsy.py --input "https://www.douyin.com/video/7900000000000000101" --comments 50 --anonymize
  ```

---

## 组合 3：吃灰收藏夹免下载救援（`scripts/favorites_rescue.py`）

- **底层 CLI 链路**：`user favorites`（微秒级 Cursor 串行分页）→ 抽样 `video text` 提取摘要 → 本地规则聚类
- **核心价值**：不下载任何视频文件、不占本地硬盘，把积灰收藏夹变成带可点击原链的结构化 Markdown 知识清单。
- **常用命令**：
  ```bash
  # 离线体验
  python3 scripts/favorites_rescue.py --demo

  # 拉取最近 30 条收藏，对前 10 条提取口播要点并保存为 Markdown
  python3 scripts/favorites_rescue.py --limit 30 --with-text 10 --out outputs/favorites-digest.md
  ```

---

## 组合 4：评论区防注入 & 敏感词安全守护（`scripts/comment_guard.py`）

- **底层 CLI 链路**：`user profile`（识别自己）→ `video list --count 1`（或指定 `--video-id`）→ `comment list` → `comment reply-list` 防重回
- **三层安全防线**：
  1. **防重回**：查 `comment reply-list`，已由作者回复的自动标 `SKIP_REPLIED`；
  2. **入站防注入 + 人工接管**：识别中英提示词注入（`BLOCK_INJECTION`）及版权/合作/金钱/隐私等敏感话题（`HANDOFF_HUMAN`）；
  3. **出站合规防火墙**：校验 `--draft-reply` 是否包含站外引流词、广告法极限词、手机号/邮箱/密钥泄露，且**仅生成 `--dry-run` 预检命令**，绝不自动批量发送。
- **常用命令**：
  ```bash
  # 离线体验 + 测试一条踩雷草稿
  python3 scripts/comment_guard.py --demo --draft-reply "谢谢支持，欢迎一起讨论交流"
  python3 scripts/comment_guard.py --demo --draft-reply "评论区回复666加我微信领全网第一资料"

  # 巡检自己最新作品的评论区（只读 + 生成 dry-run 命令）
  python3 scripts/comment_guard.py --limit 30 --check-reply-dup
  ```

---

## 组合 5：个人刷屏照妖镜 + 「今日抖音」速览（`scripts/mirror_digest.py`）

- **底层 CLI 链路**：
  - `mirror` 模式：`history video`（毫秒）+ `user likes`（毫秒）+ `user favorites`（微秒）+ `user following`（秒）
  - `digest` 模式：自动提炼高频兴趣词 → `search all --publish-time 1 --sort-type 1` → `video text` 纯文字速读
- **输出价值**：一面镜子照出刷屏高峰时段、看了不赞纯划水比例与幽灵关注名单；再把最关心的 3 个主题压缩成 3 分钟可读完的纯文字日报。
- **常用命令**：
  ```bash
  # 离线完整体验
  python3 scripts/mirror_digest.py --demo

  # 只看个人刷屏行为体检
  python3 scripts/mirror_digest.py --mode mirror --history-limit 60 --anonymize

  # 只看自定义主题的今日纯文字速览
  python3 scripts/mirror_digest.py --mode digest --topics "AI工作流,独立开发,效率工具"
  ```

---

## 组合 6：自己作品四象限复盘 & 私密预演投稿助手（`scripts/works_review.py`）

- **底层 CLI 链路**：
  - `review`：`video list`（毫秒级分页）→ 计算藏赞比/评赞比/转赞比 → 四象限分类（资料收藏型 / 转发裂变型 / 讨论争议型 / 情绪共鸣型）+ 可选 CSV 导出；
  - `publish-prep`：本地视频体积 & 标题合规检查 → 强制锁定 `private_status: 1`（仅自己可见）→ 输出分步 `--dry-run` 预演命令。
- **常用命令**：
  ```bash
  # 离线复盘与私密投稿预演
  python3 scripts/works_review.py review --demo
  python3 scripts/works_review.py publish-prep --demo

  # 真机复盘最近 20 条作品并导出 CSV
  python3 scripts/works_review.py review --count 20 --csv outputs/my-works.csv

  # 准备私密预演投稿方案（强制 --visibility private）
  python3 scripts/works_review.py publish-prep --video ./outputs/cut.mp4 --cover ./outputs/cover.png --title "标题 #话题" --visibility private
  ```
