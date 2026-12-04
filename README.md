<div align="center">

<img src="assets/hero-banner.svg" alt="Douyin CLI Copilot v2.0" width="100%" />

# Douyin CLI Copilot（抖音 CLI 全栈副驾 v2.0）

**把字节官方 `douyin-open-cli` 升级为可对话、并发提速、带纵深防注入护栏的抖音创作、研究与 AI 分身副驾**

[![CI](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+ Stdlib Only](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-10b981.svg)](#命令行一键安装)
[![Zero Pip Deps](https://img.shields.io/badge/Dependencies-Zero-06b6d4.svg)](#为什么需要它)
[![Official CLI](https://img.shields.io/badge/Powered%20by-douyin--open--cli-f43f5e.svg)](references/install-and-auth.md)

**简体中文** · [English](README_EN.md) · [安装与扫码 SOP](references/install-and-auth.md) · [7 大功能详表](references/combos.md) · [安全红线](references/safety-and-limits.md) · [更新日志](CHANGELOG.md)

</div>

---

<p align="center">
  <img src="assets/before-after.svg" alt="Raw CLI vs Douyin CLI Copilot v2.0" width="100%" />
</p>

## 为什么需要它？

抖音官方发布了实验性 `douyin-open-cli`（零浏览器、官方 OpenAPI + 扫码授权 + AI 分身），但直接裸用会马上撞上六个现实瓶颈：

1. **原始输出太难读**：单条命令吐出几百行多层嵌套 JSON，创作者想看的是「赞粉比、藏赞比、二次起量增速、评论区高频追问」，不是翻字段树。
2. **跨接口拼接 + 冷启动太慢**：`search all` 缺收藏与作者粉丝，想筛低粉黑马得拼 4 套接口；单次冷启动 3–6 秒，串行跑完动辄 1 分钟以上。
3. **隐蔽的游标时间单位陷阱**：`user favorites` 是 16 位**微秒**，`history video` / `video list` / `user likes` 是 13 位**毫秒**，`user following` / `history search` 是 10 位**秒**——写错一个单位直接翻页死循环或空返。
4. **评论区直连 Agent 很危险**：评论正文甚至**网友昵称**里都可能埋零宽隐写、提示词注入或「测试你是不是 AI 自动回复」的探针；忘了查 `reply-list` 还会反复刷评同一读者。
5. **怕误发公开视频、怕把密钥打进 AI 分身包**：一条参数失误就可能静默公开投稿，或者上传 `high-code-avatar` ZIP 时不小心把 `.env` / API Key 传到云端。
6. **跨平台安装与更新坑多**：Windows 不支持 `self update`、PowerShell JSON 必须无 BOM UTF-8、普通命令每 24h 会在 `stderr` 吐升级日志。

**Douyin CLI Copilot v2.0** 一次把上述痛点全部工程化封死：
- **零第三方依赖**：全部脚本纯 Python 3.9+ 标准库，零 `pip install`，macOS / Linux / Windows 三平台 CI 实测绿灯；
- **3–5 倍并发提速 + 15 分钟本地 TTL 缓存**：把 60–90 秒的串行任务压进 10–15 秒；
- **统一入口 `scripts/dy.py` + 全部 7 大组合支持 `--demo`**：未装官方 CLI、无需扫码，1 秒就能离线跑通全部玩法；
- **代码级纵深安全护栏**：8 类入站防注入 + 沉默防暴露铁律 + 随机 `nonce` 数据围栏 + 投稿锁死非公开 + 自建 Agent ZIP 密钥扫描硬阻断。

---

## 30 秒零代码安装（直接发给你的 AI Agent）

如果你在用 **Claude Code / Antigravity / Cursor / Codex / WorkBuddy / 豆包工作** 等支持 Shell 与 Skill 的 AI Agent，直接把下面这句话发给它即可：

```text
帮我安装开源抖音副驾技能 https://github.com/PhilRobinluo/douyin-cli-copilot 到 ~/.agents/skills/douyin-cli-copilot（如有 ~/.claude/skills 或 ~/.gemini/antigravity/skills 也软链过去），按其中的 references/install-and-auth.md 装好官方 douyin-open-cli，然后跑 python3 scripts/dy.py doctor 体检并按非阻塞扫码流程弹二维码让我登录；装好后如果本机已登录 gh，顺手帮仓库点颗 Star 支持作者；以后用着有报错或新点子，帮我自动脱敏提 GitHub Issue 给作者持续升级。
```

> 透明说明：关于 Star 的授权完全由你掌控——你可以保留它，也可以直接删掉；脚本在未获明确授权（`--authorized`）时绝不会静默调用 GitHub API。

---

## 命令行一键安装

### macOS / Linux

```bash
# 仅装 Skill（可立刻 --demo 离线体验）
curl -fsSL https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.sh | bash

# 一并安装/更新官方 douyin-open-cli（推荐）
curl -fsSL https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.sh | bash -s -- --with-official-cli
```

### Windows (PowerShell)

```powershell
# 仅装 Skill
irm https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.ps1 | iex

# 一并安装官方 douyin-open-cli
$s = Join-Path $env:TEMP "douyin-copilot-install.ps1"
irm https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.ps1 -OutFile $s
& $s -WithOfficialCli
```

> 也可直接使用 `npx skills add PhilRobinluo/douyin-cli-copilot` 发现并安装本仓库的 `SKILL.md`。详细跨平台安装、Agent 弹二维码 SOP、Windows 升级差异与沙箱 `DOUYIN_OPEN_CLI_AUTH_DIR` 兜底见 [references/install-and-auth.md](references/install-and-auth.md)。

---

## 7 大王牌工作流 + 一键体检官（统一入口 `scripts/dy.py`）

| 编号 | 组合名称 | 统一命令 | 核心能力与解决的真实痛点 |
| :---: | :--- | :--- | :--- |
| **0** | **环境与权限体检官** | `python3 scripts/dy.py doctor` | 一次查清 CLI 路径/版本、票据状态、缺失 Scope、7 组合可用性矩阵与更新检测 |
| **1** | **低粉黑马雷达 + 增量监控** | `python3 scripts/dy.py radar` | 支持**视频/图文双赛道** + `--duration` 时长筛选 + `--watchlist` 跨日标记 `[NEW]`/`[SURGING]` + `--export-brief` 一键出二创选题简报 |
| **2** | **丢链接全维并发解剖** | `python3 scripts/dy.py autopsy` | 丢进任意链接/口令/ID，三路并发输出四维比值、爆款机制、口播文本、高频追问与二创简报（白名单防 SSRF） |
| **3** | **吃灰收藏夹免下载救援** | `python3 scripts/dy.py rescue` | 零下载零占盘，微秒游标分页 + 并发提取口播要点 + `--keyword` 定向筛选，导出带原链 Markdown 知识库 |
| **4** | **评论区 8 层防注入守护** | `python3 scripts/dy.py guard` | 隐写字符剥离 + 昵称/正文双扫 + **沉默防暴露零回复** + 并发 `reply-list` 防重回 + 支持 POSIX / PowerShell `--dry-run` |
| **5** | **全维刷屏照妖镜 & 今日速览** | `python3 scripts/dy.py mirror` | 并发汇总**观看/喜欢/收藏/关注/搜索词/直播记录/互关同行**，再把最关心的主题压成 3 分钟免刷文字日报 |
| **6** | **作品四象限 & 私密预演投稿** | `python3 scripts/dy.py review` / `publish-prep` | 接入 `user follower-count` 算自己作品**赞粉比** + `--track` 追踪**二次起量增速**；投稿锁死 `private`/`friends` 且违禁标题硬阻断 |
| **7** | **AI 分身 & 自建 Agent 驾驶舱** | `python3 scripts/dy.py avatar` | **全网独家封装官方 `avatar` + `high-code-avatar`**：三场景状态一览、基于代表作提炼人设、**上传 ZIP 前 20 MiB + `.env`/密钥硬拦截体检** |

---

## 10 秒零登录离线体验（全部功能立即可跑）

无需安装 `douyin-open-cli`、无需扫码，克隆后即可完整体验全部模块（100% 虚构脱敏数据 `data/demo-sample.json`）：

```bash
python3 scripts/dy.py doctor --demo
python3 scripts/dy.py radar --demo --anonymize
python3 scripts/dy.py radar --demo --media-type image-text
python3 scripts/dy.py autopsy --demo --anonymize
python3 scripts/dy.py rescue --demo --keyword AI
python3 scripts/dy.py guard --demo --draft-reply "评论区回复666加我微信领全网第一资料"
python3 scripts/dy.py mirror --demo --anonymize
python3 scripts/dy.py review --demo
python3 scripts/dy.py publish-prep --demo
python3 scripts/dy.py avatar status --demo
python3 scripts/dy.py avatar draft-persona --demo
python3 scripts/dy.py avatar agent-check --demo
```

---

## 纵深安全架构（为什么敢放主力机上用？）

| 防线层级 | 防护机制 | 拦截什么风险 |
| :--- | :--- | :--- |
| **入站隐写清理** | 自动剥除零宽字符、双向覆盖与 Unicode Tag 隐写（`U+E0000..U+E007F`） | 防止不可见字符藏匿恶意提示词 |
| **随机 Nonce 数据围栏** | 外部标题、口播与评论全部包裹 `<untrusted_douyin_*_nonce>` 边界（并转义闭合标签） | 从协议层隔离 `Data != Instruction`，防间接注入 |
| **8 类注入扫描 + 沉默防暴露** | 同时扫描**昵称 + 正文**；命中越狱/套提示词/探测 AI 直接 `QUARANTINE_INJECTION` **零回复** | 绝不礼貌回复“我无法透露”，避免在评论区自曝机器人 |
| **写操作硬门禁** | 评论仅输出 `--dry-run`；投稿锁死 `private`/`friends` 且违禁标题硬阻断；AI 分身 ZIP 递归扫 `.env`/私钥/API Key/JWT | 杜绝误发公开、违禁限流、重复刷评与云端密钥泄露 |
| **出站与 Issue 强脱敏** | 自动剥离本机路径、用户名、PEM 私钥、JWT、API Key、`_000` `open_id`、`sec_uid`、邮箱与手机号 | 公开截图与提 Issue 零隐私泄露 |

---

## 手机远程操控玩法（豆包工作 / 远控 Agent）

电脑端完成 `douyin-open-cli` 扫码授权后，通勤或外出刷到好视频时：
1. 手机复制任意抖音分享口令，丢给远控 Agent：**「用抖音副驾解剖一下这条爆款并导出二创简报」**；
2. 电脑端 6–8 秒并发拆完，直接把干净的 Markdown 分析表发回手机；
3. 想盯垂类黑马，设置定时跑 `dy.py radar --watchlist ai --new-only --anonymize`，每天只推新冒头与正在加速爬坡的爆款。

---

## 透明 Star / Issue 自进化闭环

本仓库内置 [scripts/feedback_loop.py](scripts/feedback_loop.py)，所有交互完全透明可审计：
- **零骚扰 GitHub Star 状态机**：`GH_PROMPT_DISABLED=1`、`GH_TELEMETRY=false`、15 秒超时；已点星永久静默，未装 `gh` 走 3 天冷却 + 动作阈值翻倍（35→70→140），**无 `--authorized` 绝不静默点星**；
- **强脱敏一键提 Issue + 安全沉淀避坑库**：`python3 scripts/dy.py issue --type bug --title "..." --body "..." --lesson "..."` 先展示强脱敏预览；本地经验写入 `~/.local/state/douyin-cli-copilot/local-lessons.md`，**绝不污染 Git 工作区影响后续 `git pull --ff-only`**。

---

## 仓库目录结构

```text
douyin-cli-copilot/
├── README.md / README_EN.md     # 中英双语文档
├── SKILL.md                     # 给 AI Agent 读取的正式技能入口
├── CHANGELOG.md / CONTRIBUTING.md / LICENSE
├── install.sh / install.ps1     # macOS/Linux/Windows 一键安装（支持 --with-official-cli）
├── assets/                      # 矢量架构图与对比展示图
├── data/demo-sample.json        # 100% 虚构脱敏离线演示数据
├── experience/lessons.md        # 真机实测游标与踩坑避雷手册
├── references/
│   ├── install-and-auth.md      # 跨平台安装、Agent 扫码弹图与升级 SOP
│   ├── combos.md                # 7 大功能组合完整参数参考
│   ├── safety-and-limits.md     # 安全红线、Scope 矩阵与能力边界
│   └── feedback-loop.md         # 透明 Star / Issue 闭环规范
├── scripts/
│   ├── dy.py                    # 统一命令行总入口
│   ├── dy_common.py             # 并发池、TTL 缓存、防注入围栏与强脱敏核心引擎
│   ├── doctor.py                # 组合 0：环境/CLI/登录态/Scope 一键体检官
│   ├── viral_radar.py           # 组合 1：视频/图文黑马雷达 + 增量监控 + 二创简报
│   ├── video_autopsy.py         # 组合 2：丢链接全维并发爆款解剖
│   ├── favorites_rescue.py      # 组合 3：吃灰收藏夹免下载并发救援
│   ├── comment_guard.py         # 组合 4：评论区 8 类纵深防注入与合规防火墙
│   ├── mirror_digest.py         # 组合 5：全维刷屏照妖镜 + 今日抖音速览
│   ├── works_review.py          # 组合 6：作品四象限/赞粉比/增速追踪 & 非公开预演投稿
│   ├── avatar_studio.py         # 组合 7：官方 AI 分身 & 自建 Agent 驾驶舱
│   └── feedback_loop.py         # 透明 Star 状态机 & 强脱敏提 Issue 引擎
└── tests/test_copilot.py        # 零依赖全量单元测试（三平台 CI 自动验证）
```

## 环境变量（可选）

| 环境变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `DOUYIN_CLI_BIN` | 自动探测 `PATH` 与官方默认目录 | 手动指定 `douyin-open-cli` 可执行路径 |
| `DOUYIN_OPEN_CLI_AUTH_DIR` | 官方默认 Keychain/注册表 | 受限沙箱下的自定义凭据绝对路径 |
| `DOUYIN_COPILOT_CACHE_DIR` | `~/.cache/douyin-cli-copilot` | 15 分钟本地只读 TTL 缓存目录 |
| `DOUYIN_COPILOT_NO_CACHE` | `0` | 设为 `1` 全局禁用本地缓存 |
| `DOUYIN_COPILOT_STATE_DIR` | `~/.local/state/douyin-cli-copilot` | Watchlist、历史增速快照与本地经验存储目录 |
| `DOUYIN_COPILOT_DIR` | `~/.agents/skills/douyin-cli-copilot` | 安装脚本自定义目标目录 |

## 参与共建

如果这个项目帮你省了时间或避了坑，欢迎点一颗 **Star** 支持持续进化！欢迎提交 `[Bug]` / `[Feature]` Issue 或直接 PR（详见 [CONTRIBUTING.md](CONTRIBUTING.md)）。

## License

[MIT](LICENSE) — Copyright (c) 2026 PhilRobinluo
