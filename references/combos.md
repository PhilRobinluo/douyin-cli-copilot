# 9 大核心功能组合详表（Combos Reference v2.2）

所有脚本位于 `scripts/`，纯 Python 3.9+ 标准库实现，零 `pip install`，均可通过统一入口 `python3 scripts/dy.py <子命令>` 或直接执行对应脚本调用，全面支持 `--demo`（离线体验）与 `--json`（结构化编排）。独立只读查询默认启用 3–4 线程并发与 15 分钟本地 TTL 缓存（可用 `--no-cache` 绕过）。

---

## 组合 0：环境与权限一键体检（`scripts/doctor.py` / `dy.py doctor`）

- 检查本机 OS / Python / `gh` / `douyin-open-cli` 路径与版本、Access Token 状态与过期时间、缺失 Scope，并直接输出 7 大工作流可用性矩阵。
- 可追加 `--check-update` 检测官方 CLI 新版（Windows 会自动提示使用 `install.ps1 -Force -AddToPath` 而非 `self update`）。

```bash
python3 scripts/dy.py doctor
python3 scripts/dy.py doctor --check-update --json
```

---

## 组合 1：低粉黑马视频 / 图文雷达 + 增量监控 + 二创简报（`scripts/viral_radar.py` / `dy.py radar`）

- **底层 CLI 链路**：`search all`（支持 `--duration` 时长筛选）或 `search image-text`（图文赛道）→ 并发批量 `video get` → 并发 `search users`（带 TTL 缓存）→ Top N 并发 `comment list`
- **新增 v2.0 能力**：
  - `--duration {0,1~5,5~10000}`：精准区隔 1 分钟快口播、1–5 分钟深度科普与 5 分钟以上长视频；
  - `--media-type image-text`：直接扫描抖音图文赛道高收藏干货；
  - `--watchlist <名称> [--new-only]`：有状态跨日增量监控，自动标记 `[NEW]` 新冒头黑马与 `[SURGING +xxx]` 正在爬坡的爆款；
  - `--export-brief <路径>`：直接输出反抄袭二创选题简报，把 Top 3 切角 + 评论区高频痛点压成开拍框架。
- **常用命令**：
  ```bash
  python3 scripts/dy.py radar --demo
  python3 scripts/dy.py radar --demo --media-type image-text
  python3 scripts/dy.py radar --keyword "AI工作流" --days 7 --duration 1~5 --watchlist ai-daily --new-only --anonymize --export-brief outputs/ai-brief.md
  ```

---

## 组合 2：丢链接全维并发爆款解剖（`scripts/video_autopsy.py` / `dy.py autopsy`）

- **底层 CLI 链路**：白名单域名短链 302 解析（防 SSRF）→ `video get` → **三路并发** `video text` + 分页 `comment list` + `search users`
- **v2.0 升级**：真机耗时从 ~22 秒压至 ~6–8 秒；`--anonymize` 同步清洗评论正文中的 `@提及`；支持 `--export-brief <路径>` 直接生成二创结构简报；外部文本与评论均套随机 `nonce` 数据围栏。
- **常用命令**：
  ```bash
  python3 scripts/dy.py autopsy --demo --anonymize --export-brief outputs/autopsy-brief.md
  python3 scripts/dy.py autopsy --input "https://www.douyin.com/video/7900000000000000101" --comments 50 --anonymize
  ```

---

## 组合 3：吃灰收藏夹免下载并发救援（`scripts/favorites_rescue.py` / `dy.py rescue`）

- **底层 CLI 链路**：`user favorites`（微秒级 Cursor 串行分页）→ **并发** `video text`（带 TTL 缓存）→ 主题聚类
- **v2.0 升级**：10 条口播提取从 ~50 秒压至 ~15 秒；新增 `--keyword <词>` 可从几百条收藏里定向捞出某个主题的干货清单。
- **常用命令**：
  ```bash
  python3 scripts/dy.py rescue --demo --keyword "AI"
  python3 scripts/dy.py rescue --limit 30 --with-text 10 --out outputs/favorites-digest.md
  ```

---

## 组合 4：评论区 8 类纵深防注入 & 敏感词安全守护（`scripts/comment_guard.py` / `dy.py guard`）

- **底层 CLI 链路**：`user profile`（识别本人）→ `video list` → 分页 `comment list` → **并发** `comment reply-list` 防重回
- **纵深防线**：
  1. **隐写剥离 + 昵称/正文双扫**：先剥除零宽字符、双向覆盖与 Unicode Tag 隐写，再同时扫描评论者昵称与正文 8 类攻击（指令覆写、伪造系统标签、套取提示词/资产、命令劫持、编码绕过、探测 AI 探针、借刀杀人复读、白嫖算力）；
  2. **沉默防暴露铁律**：命中即 `QUARANTINE_INJECTION` 隔离打码，**零回复**（绝不礼貌拒绝自曝 AI 机器人）；
  3. **防重回零静默降级**：身份获取失败或某条 `reply-list` 失败时显式告警，绝不静默误判 `SAFE`；
  4. **跨平台 `--dry-run`**：支持 `--shell posix` 与 `--shell powershell`（UTF-8 无 BOM `--text-file`），永不自动发评。
- **常用命令**：
  ```bash
  python3 scripts/dy.py guard --demo --draft-reply "谢谢支持，欢迎一起讨论"
  python3 scripts/dy.py guard --demo --draft-reply "评论区回复666加我微信领全网第一资料"
  python3 scripts/dy.py guard --limit 30 --check-reply-dup --shell powershell
  ```

---

## 组合 5：全维刷屏照妖镜 + 「今日抖音」纯文字速览（`scripts/mirror_digest.py` / `dy.py mirror`）

- **底层 CLI 链路**：
  - `mirror` 模式：**并发拉取** `history video`（毫秒）+ `user likes`（毫秒）+ `user favorites`（微秒）+ `user following`（秒）+ **`history search`（搜索历史词）+ `history live`（直播停留记录）+ `user mutuals`（互关同行池）**；
  - `digest` 模式：融合观看/收藏/搜索词提炼高频兴趣 → **并发** `search all` + **并发** `video text` 压缩成 3 分钟纯文字日报（支持 `--out` 保存）。
- **常用命令**：
  ```bash
  python3 scripts/dy.py mirror --demo
  python3 scripts/dy.py mirror --mode mirror --history-limit 60 --anonymize
  python3 scripts/dy.py mirror --mode digest --topics "AI工作流,独立开发,效率工具" --out outputs/today-douyin.md
  ```

---

## 组合 6：自己作品四象限 / 赞粉比 / 二次起量复盘 & 非公开预演投稿（`scripts/works_review.py`）

- **`review`（`dy.py review`）**：
  - 并发调用 `video list` + **`user follower-count`**，首次补齐自己每条作品的**赞粉比**；
  - 新增 **`--track`** 跨日增速追踪（落盘 `~/.local/state/douyin-cli-copilot/works-history.jsonl`），自动算出 `Δ赞/Δ藏` 并标出「二次起量」黑马；支持 `--csv` 导出。
- **`publish-prep`（`dy.py publish-prep`）**：
  - 专用 1000 字视频标题合规审校（不再误套 300 字评论回复限制），**标题不合规时硬阻断，拒绝生成上传与投稿命令**；
  - 严格锁死 `--visibility private`（`private_status: 1`）或 `friends`（`private_status: 2`），拒绝静默公开；支持 `--publish-way video|slides`、`--download allow|disallow` 与 `--shell powershell` 无 BOM `@publish.json` 模板。
- **常用命令**：
  ```bash
  python3 scripts/dy.py review --demo
  python3 scripts/dy.py review --count 20 --track --csv outputs/my-works.csv
  python3 scripts/dy.py publish-prep --video ./outputs/cut.mp4 --cover ./outputs/cover.png --title "标题 #话题" --visibility private --download disallow
  ```

---

## 组合 7：官方 AI 分身 & 自建 Agent 分身驾驶舱（`scripts/avatar_studio.py` / `dy.py avatar`）

覆盖官方 `douyin-open-cli` 另一半高阶能力（`avatar` + `high-code-avatar`），全部只读或预演，绝不静默开通场景或上传代码：

1. **`status`**：并发汇总在线人设（`avatar profile get`）、三大场景（评论 / AI 聊天 / 私聊）开关与内外部运行时（`avatar biz list`）、音色生成状态（`avatar voice query`，按官方规则自动隐去内部 `voice_id`）及自建 Agent 部署状态（`high-code-avatar get` + `publish status` 是否 `DEPLOYED`）。
2. **`draft-persona`**：读取自己高赞/高收藏代表作，提炼干净合规的分身人设草稿，生成 `avatar profile update` 与 `avatar create --async-generate-profile=false` 的 `--dry-run` 命令。
3. **`agent-check`**：上传自建 Agent ZIP 前执行硬体检——校验合法 ZIP、官方 **20 MiB** 硬上限、路径穿越检查，并**递归扫描包内文件是否存在 `.env` / `.git` / 私钥 / API Key / JWT 泄密**，一旦命中即硬阻断，通过后再输出 4 步 `code upload → publish start → publish status (DEPLOYED) → biz runtime update` 预演命令。

```bash
python3 scripts/dy.py avatar status --demo
python3 scripts/dy.py avatar draft-persona --demo
python3 scripts/dy.py avatar agent-check --demo
python3 scripts/dy.py avatar agent-check --zip ./dist/my-agent.zip --biz-id format
```

---

## 组合 8：同行对标账号深度运营拆解 & 监控池（`scripts/account_radar.py` / `dy.py account`）

- **严格官方边界**：纯官方 CLI 链路（`search users` + `search all` + 批量 `video get`），零爬虫绕签；显式声明口径为「公开高赞搜索样本中位数」，并拒绝主页链接/`sec_uid` 误用。
- **核心能力**：
  1. **`--hint <领域词>` 消歧 + 高赞二次补页**：解决热门重名大号干扰，`OpenUserId` 聚类 + 领域词加权锁定目标创作者，有效样本量提升 3–5 倍；
  2. **系列 vs 非系列起量对比**：自动识别 `【系列】` 与高频 `#标签`，分别算点赞/收藏中位数与相对倍率；
  3. **持久对标监控池（`watch-add` / `watch-list` / `watch-remove` / `watch-scan`）**：配置与快照安全存于 `~/.local/state/douyin-cli-copilot/`（不污染 Git 仓），每日一键扫描全部对标账号的 `[NEW]` 上新与 `[SURGING +Δ赞]` 二次起量异动。

```bash
python3 scripts/dy.py account --demo --anonymize
python3 scripts/dy.py account --account "<博主准确昵称>" --hint "AI 开源" --pages 3 --export-brief outputs/peer-brief.md

# 维护对标账号监控列表 & 每日跨日增量巡检
python3 scripts/dy.py account watch-add --account "<博主昵称>" --hint "AI 开源" --category "AI工具"
python3 scripts/dy.py account watch-list
python3 scripts/dy.py account watch-scan --days 7 --export-brief outputs/peer-daily.md
```

---

## 组合 9：选题「搜索结果低粉爆款验证法」（`scripts/topic_validator.py` / `dy.py topic-check`）

- **立项核心逻辑**：开拍前先去抖音搜索结果里查同主题近期有没有**低粉爆款视频**——**有近期低粉爆款就做（`GO`），连 1 条都没有就不做（`NO-GO`）**，仅大号跑出或苗头偏薄则亮黄灯（`CAUTION`），省下 4 小时盲拍沉没成本。
- **支持单题深验与多题批量 PK**：自动结合官方时间桶与 `video get` 精确 `create_time` 过滤近 N 天（默认 30 天）、并发核验作者粉丝数、区分「低粉黑马 / 早期高藏苗头 / 仅大号高赞」，且 `NO-GO` 零浪费快速止损、`GO` 自动抓取头部低粉样本口播切角。

```bash
# 离线体验 3 选题红绿灯 PK（GO / CAUTION / NO-GO）
python3 scripts/dy.py topic-check --demo --anonymize

# 单选题开拍前验证（近 30 天、粉丝 <= 5 万、点赞 >= 500）
python3 scripts/dy.py topic-check --topic "Claude写代码" --recent-days 30 --max-followers 50000 --min-likes 500

# 3 个候选选题批量 PK，直接选出今天先拍哪一条
python3 scripts/dy.py topic-check --topics "Claude写代码,AI做PPT,本地数字人" --recent-days 30 --export-brief outputs/topic-go-nogo.md
```

---

## 零依赖 1080×1440 社交分享卡工坊（`scripts/card_studio.py` / `dy.py card`）

- 纯 Python 3 标准库直出 1080×1440 矢量 SVG + 独立 HTML（无需安装 Playwright / Chromium），提供 3 套模板：`checkup`（抖音算法确诊单）、`receipt`（深夜算法小票）、`creator`（创作者四象限战报）；如本机已装 Chrome/Edge，可加 `--png` 顺手导出高清 PNG。

```bash
python3 scripts/dy.py card --style checkup --tone warm --demo --out outputs/my-checkup
python3 scripts/dy.py card --style receipt --tone sharp --demo --out outputs/my-receipt
python3 scripts/dy.py card --style creator --demo --out outputs/my-creator
```
