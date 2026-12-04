<div align="center">

<img src="assets/hero-banner.svg" alt="Douyin CLI Copilot v2.1" width="100%" />

# Douyin CLI Copilot v2.2

**Full-Stack Douyin Operations Agent Skill built strictly within ByteDance's official `douyin-open-cli` boundaries — zero pip dependencies, open-source MIT**

[![CI](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+ Stdlib Only](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-10b981.svg)](#quick-install)
[![Zero Pip Deps](https://img.shields.io/badge/Dependencies-Zero-06b6d4.svg)](#core-workflows)

[简体中文](README.md) · [China Mirror](https://douyin.luolaoshi.club) · **English** · [Boundaries & FAQ](references/capabilities-and-boundaries.md) · [Install & QR Auth SOP](references/install-and-auth.md) · [Changelog](CHANGELOG.md)

</div>

---

## Core Workflows (`scripts/dy.py`)

Zero third-party dependencies (pure Python 3.9+ stdlib — no Playwright, no Chromium, no pip installs), 3–5x bounded parallel speedup + 15-min local TTL cache, CI-verified across Windows, Ubuntu, and macOS:

| # | Command | Operational Capability |
| :---: | :--- | :--- |
| **0** | `python3 scripts/dy.py doctor` | Checks CLI binary, version, token expiry, scopes & 9-workflow readiness matrix |
| **1** | `python3 scripts/dy.py radar` | Low-follower viral radar (**video & image-text**), `--duration` filter, stateful `--watchlist` (`NEW` / `SURGING`), pain-point mining & remake brief export |
| **2** | `python3 scripts/dy.py autopsy` | 3-way parallel video breakdown from URL/share text/ID (ratios, transcript with `28001007` fallback, top audience questions & remake brief) |
| **3** | `python3 scripts/dy.py rescue` | Zero-download favorites organizer (microsecond pagination, parallel transcripts & `--keyword` filter) |
| **4** | `python3 scripts/dy.py guard` | 8-layer prompt-injection & AI-probe quarantine (nickname + body, Silent Non-Disclosure), parallel duplicate-reply check & POSIX/PowerShell `--dry-run` |
| **5** | `python3 scripts/dy.py mirror` | Field-calibrated scrolling mirror (excludes self from unfollowed list, travel `--tz-offsets`, late-night night count, encrypted search count, 5-min cache) + daily text digest |
| **6** | `python3 scripts/dy.py review` / `publish-prep` | Own-account 4-quadrant review + **like/follower ratio** + `--track` velocity + 5-min cache; non-public publish preview with 120s uplink estimator & compliance hard-block |
| **7** | `python3 scripts/dy.py avatar` | Official AI Avatar & Self-Hosted Agent (`high-code-avatar`) cockpit: 3-scenario runtime matrix, persona drafting & 20 MiB + secret-leak ZIP preflight |
| **8** | `python3 scripts/dy.py account` | **Peer creator benchmark & persistent Watchlist Monitor**: `--hint` disambiguation, `OpenUserId` clustering, **series vs non-series lift**, plus `watch-add/list/scan` daily delta alerts |
| **9** | `python3 scripts/dy.py topic-check` | **Topic Go/No-Go Validator**: checks Douyin search results for recent low-follower viral hits (`GO` / `CAUTION` / `NO-GO`) before filming — supports single topic & batch PK tournaments |
| **+** | `python3 scripts/dy.py card` | **Zero-dependency 1080×1440 shareable SVG + HTML cards** (`checkup` / `receipt` / `creator`, optional system Chrome `--png`) |

## Quick Install

```bash
# macOS / Linux (GitHub upstream; add --with-official-cli to also install douyin-open-cli)
curl -fsSL https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.sh | bash -s -- --with-official-cli

# Mainland China mirror (Cloudflare-accelerated, no VPN or git required)
curl -fsSL https://douyin.luolaoshi.club/install.sh | bash -s -- --with-official-cli
```

```bash
# Try everything offline in 10 seconds (zero login required)
python3 scripts/dy.py doctor --demo
python3 scripts/dy.py account --demo --anonymize
python3 scripts/dy.py card --style checkup --demo --out outputs/demo-checkup
python3 scripts/dy.py card --style creator --demo --out outputs/demo-creator
```

## License

[MIT](LICENSE) — Copyright (c) 2026 PhilRobinluo
