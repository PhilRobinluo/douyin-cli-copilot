<div align="center">

<img src="assets/hero-banner.svg" alt="Douyin CLI Copilot v2.1" width="100%" />

# Douyin CLI Copilot（抖音官方 CLI 全栈运营副驾 v2.2）

**明确边界，在官方 `douyin-open-cli` 能力内把抖音运营做到最深、最快、最安全——零第三方依赖，大方开源**

[![CI](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+ Stdlib Only](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-10b981.svg)](#命令行一键安装)
[![Zero Pip Deps](https://img.shields.io/badge/Dependencies-Zero-06b6d4.svg)](#它能做与不能做实测清晰边界)
[![Official CLI](https://img.shields.io/badge/Powered%20by-douyin--open--cli-f43f5e.svg)](references/install-and-auth.md)

**简体中文** · [国内镜像落地页](https://douyin.luolaoshi.club) · [English](README_EN.md) · [能做与不能做](references/capabilities-and-boundaries.md) · [安装与扫码 SOP](references/install-and-auth.md) · [9 大功能详表](references/combos.md) · [更新日志](CHANGELOG.md)

</div>

---

## 装进你的 AI Agent 以后，用大白话就能干这 10 件事

兼容 **Claude Code / Antigravity / Cursor / Codex / WorkBuddy / 豆包工作**，**零 `pip install`、零 Playwright 浏览器下载**：

| 运营场景 | 你直接对 AI 这样说 | 底层自动执行（统一入口 `dy.py`） |
| :--- | :--- | :--- |
| **选题立项红绿灯** | 「先帮我用搜索结果验证法看这 3 个选题能不能做」 | **`dy.py topic-check`**（NEW）：搜近 30 天有没有**低粉爆款**——有就 `GO` 开拍，仅大号跑出亮 `CAUTION`，连 1 个都没有直接 `NO-GO` 止损 |
| **同行对标 & 监控池** | 「把这个账号加入对标监控池，顺便拆它靠什么系列起量」 | **`dy.py account`** + **`watch-add/scan`**：`--hint` 领域消歧 + `OpenUserId` 去重、拆系列倍率、持久对标池每日抓 `[NEW]` / `[SURGING]` 异动 |
| **低粉黑马雷达** | 「查近 7 天 1–5 分钟的 AI 工作流低粉黑马」 | `dy.py radar`：支持**视频 + 图文**双赛道、算赞粉比/藏赞比、`--watchlist` 跨日增量追踪、一键出二创简报 |
| **丢链接拆爆款** | 「帮我拆解这条抖音链接」+ 分享口令 | `dy.py autopsy`：三路并发 6–8 秒拉齐四维比值、爆款机制、完整口播文本（`28001007` 自动兜底）与高频追问 |
| **吃灰收藏救援** | 「免下载把我的抖音收藏夹整理成清单」 | `dy.py rescue`：零视频下载、微秒游标分页、并发提口播要点、支持关键词定向筛选 |
| **评论 8 层防注入** | 「巡检我最新作品的评论，帮我起草合规回复」 | `dy.py guard`：隐写剥离 + **昵称/正文双扫** + 探测 AI **沉默防暴露零回复** + 并发防重回 + `--dry-run` |
| **照妖镜 + 分享卡** | 「给我照个抖音算法确诊单，顺便速览今日抖音」 | `dy.py mirror` + `dy.py card`：跨时区/熬夜夜数校准，**纯标准库直出 1080×1440 高清算法确诊单/小票** |
| **自己作品复盘** | 「复盘我最近 20 条作品，看哪条在二次起量」 | `dy.py review --track`：接官方粉丝数算自己**赞粉比**、四象限分型、跨日增速追踪、导出 CSV & 战报卡 |
| **私密预演投稿** | 「把这个视频准备好私密发抖音」 | `dy.py publish-prep`：锁死 `private`/`friends`、120s 上传带宽估算、违禁标题硬阻断，停在确认前一步 |
| **AI 分身驾驶舱** | 「查一下我抖音 AI 分身状态 / 体检自建 Agent 包」 | `dy.py avatar`：三场景（评论/AI 聊天/私聊）运行时状态、代表作提炼人设、**ZIP 20 MiB + `.env`/密钥防泄密阻断** |

<p align="center">
  <img src="assets/before-after.svg" alt="Raw CLI vs Douyin CLI Copilot" width="100%" />
</p>

### 零依赖 1080×1440 高清分享卡样张（纯 Python 标准库直出，不用装 Playwright）

<p align="center">
  <img src="assets/card-checkup-demo.svg" alt="抖音算法确诊单样例" width="46%" />
  &nbsp;&nbsp;
  <img src="assets/card-creator-demo.svg" alt="创作者四象限战报样例" width="46%" />
</p>

---

## 它能做与不能做（实测清晰边界）

我们把官方 `douyin-open-cli` 的真实能力边界摊在阳光下，不吹牛、不碰灰产（完整 10 问见 [references/capabilities-and-boundaries.md](references/capabilities-and-boundaries.md)）：

- **能替我刷推荐流、自动点赞或关注吗？** 不能刷，能替你「看」：读得到你近 30 天观看历史、全量喜欢/收藏/关注，也能按关键词搜当天高赞视频读完文稿写速览；官方 CLI 没有推荐流与点赞/关注写命令。
- **能分析别人的账号吗？** 能，但口径明确是「**官方 CLI 高赞搜索样本**」（官方 CLI 没有列别人全量主页的命令，也不支持用 `sec_uid` 搜人）；脚本用 `OpenUserId` 多数票解决同名歧义，绝不拿样本冒充全量。
- **有播放量、完播率曲线吗？** 官方接口没有。本工具聚焦**赞粉比、藏赞比、评赞比、转赞比**，并通过每日 `dy.py review --track` 本地快照捕捉「二次起量」增速。
- **能读到我搜过什么词吗？** 官方 `history search` 返回的是 `encrypted_query` 密文，本工具如实统计搜索频次，不编造明文。
- **能自动批量评论别人视频 / 截流引流吗？** **永久不做**，代码与协议均写死禁止；所有写操作默认 `--dry-run` 或非公开可见。
- **能自动回普通私信吗？** 普通私信无 CLI 命令，合规路径是配置官方 AI 分身的「私聊」场景（`dy.py avatar`）。
- **数据会上传吗？** **零上传**，票据与全部缓存/快照/分享卡 100% 留在本机。

---

## 30 秒零代码安装（直接发给你的 AI Agent）

直接把下面这句话发给 **Claude Code / Antigravity / Cursor / Codex / WorkBuddy / 豆包工作**：

```text
帮我安装开源抖音运营副驾 https://github.com/PhilRobinluo/douyin-cli-copilot 到 ~/.agents/skills/douyin-cli-copilot（如有 ~/.claude/skills 或 ~/.gemini/antigravity/skills 也软链过去），按其中的 references/install-and-auth.md 装好官方 douyin-open-cli，然后跑 python3 scripts/dy.py doctor 体检并按非阻塞扫码流程弹二维码让我登录；装好后如果本机已登录 gh，顺手帮仓库点颗 Star 支持作者；以后用着有报错或新点子，帮我自动脱敏提 GitHub Issue 给作者持续升级。
```

> 透明说明：Star 授权完全由你掌控，可保留也可删掉；脚本在未获明确授权（`--authorized`）时绝不会静默调用 GitHub API。

---

## 命令行一键安装

> **国内免梯镜像站（推荐）**：**[https://douyin.luolaoshi.club](https://douyin.luolaoshi.club)**（Cloudflare 边缘加速，无需代理、无需 `git`，2 秒直装；也可直接从镜像页下载 `main.tar.gz` / `main.zip`）

### macOS / Linux

```bash
# 国内免梯直装 Skill（推荐，2 秒完成）
curl -fsSL https://douyin.luolaoshi.club/install.sh | bash

# 国内免梯直装 Skill + 同步安装/更新字节官方 douyin-open-cli（全家桶推荐）
curl -fsSL https://douyin.luolaoshi.club/install.sh | bash -s -- --with-official-cli

# GitHub 直连源（海外或已配代理环境）
curl -fsSL https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.sh | bash -s -- --with-official-cli
```

### Windows (PowerShell)

```powershell
# 国内免梯直装 Skill（推荐，无需 git）
irm https://douyin.luolaoshi.club/install.ps1 | iex

# 国内免梯直装 Skill + 同步安装官方 douyin-open-cli
$env:WITH_OFFICIAL_CLI='1'; irm https://douyin.luolaoshi.club/install.ps1 | iex

# GitHub 直连源（海外或已配代理环境）
irm https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.ps1 | iex
```

> 详细跨平台安装、Agent 弹二维码 SOP、Windows 升级差异（`install.ps1 -Force`）与沙箱 `DOUYIN_OPEN_CLI_AUTH_DIR` 见 [references/install-and-auth.md](references/install-and-auth.md)。

---

## 10 秒零登录离线体验（全部模块立即可跑）

无需安装 `douyin-open-cli`、无需扫码，克隆后直接验证全部模块（100% 虚构脱敏数据 `data/demo-sample.json`）：

```bash
python3 scripts/dy.py doctor --demo
python3 scripts/dy.py topic-check --demo --anonymize
python3 scripts/dy.py account --demo --anonymize
python3 scripts/dy.py account watch-scan --demo --anonymize
python3 scripts/dy.py radar --demo --anonymize
python3 scripts/dy.py radar --demo --media-type image-text
python3 scripts/dy.py autopsy --demo --anonymize
python3 scripts/dy.py rescue --demo --keyword AI
python3 scripts/dy.py guard --demo --draft-reply "评论区回复666加我微信领全网第一资料"
python3 scripts/dy.py mirror --demo --anonymize
python3 scripts/dy.py review --demo
python3 scripts/dy.py publish-prep --demo
python3 scripts/dy.py avatar status --demo
python3 scripts/dy.py avatar agent-check --demo
python3 scripts/dy.py card --style checkup --demo --out outputs/demo-checkup
python3 scripts/dy.py card --style creator --demo --out outputs/demo-creator
```

---

## 纵深安全架构（为什么敢放主力机上用？）

| 防线层级 | 防护机制 | 拦截什么风险 |
| :--- | :--- | :--- |
| **入站隐写清理** | 自动剥除零宽字符、双向覆盖与 Unicode Tag 隐写（`U+E0000..U+E007F`） | 防止不可见字符藏匿恶意指令 |
| **随机 Nonce 数据围栏** | 外部标题、口播与评论全部包裹 `<untrusted_douyin_*_nonce>` 边界并转义闭合标签 | 从协议层隔离 `Data != Instruction` |
| **8 层防注入 + 沉默防暴露** | 同时扫描**昵称 + 正文**；命中越狱/套提示词/探测 AI 直接 `QUARANTINE_INJECTION` **零回复** | 绝不礼貌拒绝从而在评论区自曝机器人 |
| **写操作硬门禁** | 评论仅输出 `--dry-run`；投稿锁死 `private`/`friends` 且违禁标题硬阻断；AI 分身 ZIP 递归扫 `.env`/私钥/API Key/JWT | 杜绝误发公开、违禁限流、重复刷评与云端密钥泄露 |
| **出站与 Issue 强脱敏** | 自动剥离本机路径、用户名、PEM 私钥、JWT、API Key、`_000` `open_id`、`sec_uid`、邮箱与手机号 | 公开截图与提 Issue 零隐私泄露 |

---

## 透明自进化闭环（版本检查 · Star 状态机 · 脱敏 Issue）

- **每 30 天无打扰版本检查**：`python3 scripts/dy.py check-update` 只读远端 Git Tag（状态落 `~/.local/state/douyin-cli-copilot/update-check.json`，绝不污染仓库、绝不自动改文件，支持 `--disable` 关闭）。
- **零骚扰 GitHub Star 状态机**：`GH_PROMPT_DISABLED=1`、`GH_TELEMETRY=false`、15 秒超时；已点星永久静默，未装 `gh` 走 3 天冷却 + 动作阈值翻倍（35→70→140），无 `--authorized` 绝不静默点星。
- **强脱敏一键提 Issue**：`python3 scripts/dy.py issue --type bug --title "..." --body "..." --lesson "..."` 先输出脱敏预览确认；本地避坑经验落用户状态目录，永不破坏 `git pull --ff-only`。

---

## 仓库目录结构

```text
douyin-cli-copilot/
├── README.md / README_EN.md     # 中英双语旗舰文档
├── SKILL.md                     # 给 AI Agent 读取的正式技能入口 (v2.1.0)
├── CHANGELOG.md / CONTRIBUTING.md / LICENSE
├── install.sh / install.ps1     # 跨平台一键安装（支持 --with-official-cli）
├── assets/                      # 高清矢量架构图、对比图与分享卡样张
├── data/demo-sample.json        # 100% 虚构脱敏离线演示数据
├── experience/lessons.md        # 真机实测接口真相与避坑手册
├── references/
│   ├── capabilities-and-boundaries.md # 「它能做与不能做」10 条边界直答
│   ├── install-and-auth.md      # 跨平台安装、Agent 扫码弹图与升级 SOP
│   ├── combos.md                # 8 大组合 + 分享卡完整参数参考
│   ├── safety-and-limits.md     # 安全红线与 Scope 矩阵
│   ├── feedback-loop.md         # 透明 Star / Issue 闭环规范
│   └── about-author.md          # 克制版作者信息（按需读取）
├── scripts/
│   ├── dy.py                    # 统一命令行总入口
│   ├── dy_common.py             # 并发池、TTL 缓存、只读重试、防注入围栏与强脱敏引擎
│   ├── doctor.py                # 组合 0：环境/CLI/登录态/8组合权限体检
│   ├── viral_radar.py           # 组合 1：视频/图文黑马雷达 + 增量监控 + 二创简报
│   ├── video_autopsy.py         # 组合 2：丢链接全维并发爆款解剖
│   ├── favorites_rescue.py      # 组合 3：吃灰收藏夹免下载并发救援
│   ├── comment_guard.py         # 组合 4：评论区 8 层纵深防注入与合规防火墙
│   ├── mirror_digest.py         # 组合 5：全维刷屏照妖镜（跨时区/直播/互关/加密搜索）+ 今日速览
│   ├── works_review.py          # 组合 6：作品四象限/赞粉比/增速追踪 & 非公开预演投稿
│   ├── avatar_studio.py         # 组合 7：官方 AI 分身 & 自建 Agent 驾驶舱
│   ├── account_radar.py         # 组合 8：同行对标账号深度运营拆解
│   ├── card_studio.py           # 零依赖 1080×1440 社交分享卡引擎（SVG + HTML + 可选 PNG）
│   └── feedback_loop.py         # 30 天版本检查、透明 Star 状态机 & 强脱敏提 Issue
└── tests/test_copilot.py        # 零依赖全量单元测试（三平台 7 矩阵 CI 绿灯）
```

## 参与共建

如果这套工具帮你省下了数千元数据订阅费或避开了接口大坑，欢迎点一颗 **Star** 支持持续开源进化！欢迎提交 `[Bug]` / `[Feature]` Issue 或 PR（详见 [CONTRIBUTING.md](CONTRIBUTING.md)）。

## License

[MIT](LICENSE) — Copyright (c) 2026 PhilRobinluo
