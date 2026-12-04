<div align="center">

<img src="assets/hero-banner.svg" alt="Douyin CLI Copilot v2.0" width="100%" />

# Douyin CLI Copilot v2.0

**Zero-dependency AI Agent Skill & Full-Stack Copilot built on ByteDance's official `douyin-open-cli`**

[![CI](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PhilRobinluo/douyin-cli-copilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+ Stdlib Only](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-10b981.svg)](#quick-install)
[![Zero Pip Deps](https://img.shields.io/badge/Dependencies-Zero-06b6d4.svg)](#why-douyin-cli-copilot)

[简体中文](README.md) · **English** · [Install & QR Auth SOP](references/install-and-auth.md) · [Changelog](CHANGELOG.md)

</div>

---

## Why Douyin CLI Copilot?

ByteDance's official `douyin-open-cli` unlocks official OpenAPI access without brittle browser scraping — but raw CLI commands return hundreds of lines of nested JSON, mix **microsecond / millisecond / second** pagination cursors across endpoints, incur 3–6s SDK cold starts per call, and expose LLM agents to indirect prompt injection from public comments.

**Douyin CLI Copilot v2.0** turns `douyin-open-cli` into a fast, battle-hardened, zero-dependency copilot for **Claude Code, Antigravity, Cursor, Codex, WorkBuddy, and Doubao Work**:

- **Zero third-party dependencies**: Pure Python 3.9+ stdlib, zero `pip install`, CI-tested across Ubuntu, macOS, and Windows.
- **3–5x faster live runs**: Bounded parallel execution (`parallel_map`) + 15-minute local TTL cache (`--no-cache` to bypass).
- **Instant offline `--demo` mode**: Try every single workflow in 1 second with 100% synthetic data — no login required.
- **Defense-in-depth security**: Strips zero-width & Unicode Tag steganography, wraps external content in randomized-nonce data fences, enforces Silent Non-Disclosure on AI-probe/injection comments, locks publish previews to `private`/`friends`, and scans self-hosted AI Avatar ZIPs for leaked `.env`/API keys/private keys before upload.

---

## 7 Core Workflows + Preflight Doctor (`scripts/dy.py`)

| # | Command | What It Does |
| :---: | :--- | :--- |
| **0** | `python3 scripts/dy.py doctor` | Checks CLI binary, version, token status, missing scopes, update status & 7-workflow readiness matrix |
| **1** | `python3 scripts/dy.py radar` | Low-follower dark-horse viral radar (**video & image-text**), `--duration` filter, stateful `--watchlist` (`NEW` / `SURGING` deltas), pain-point mining & `--export-brief` |
| **2** | `python3 scripts/dy.py autopsy` | Drop any Douyin URL / share text / ID for 3-way parallel full autopsy (ratios, viral mechanism, transcript, top audience questions & remake brief) |
| **3** | `python3 scripts/dy.py rescue` | Zero-download favorites organizer with microsecond pagination, parallel transcript extraction & `--keyword` filtering |
| **4** | `python3 scripts/dy.py guard` | 8-category prompt-injection & AI-probe quarantine (nickname + body), parallel duplicate-reply check, outbound DLP & POSIX/PowerShell `--dry-run` commands |
| **5** | `python3 scripts/dy.py mirror` | Full-dimension scrolling mirror (watch / likes / favorites / following / **search history / live rooms / mutuals**) + 3-minute text-only daily digest |
| **6** | `python3 scripts/dy.py review` / `publish-prep` | 4-quadrant creator review with **own like/follower ratio** & `--track` velocity delta; non-public publish preview with hard compliance blocking |
| **7** | `python3 scripts/dy.py avatar` | **Official AI Avatar & Self-Hosted Agent (`high-code-avatar`) Studio**: persona/3-scenario/voice/deployment dashboard, persona drafting & 20 MiB + secret-leak ZIP preflight |

---

## Quick Install

### macOS / Linux
```bash
# Install Skill + optionally official douyin-open-cli in one shot
curl -fsSL https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.sh | bash -s -- --with-official-cli
```

### Windows (PowerShell)
```powershell
$s = Join-Path $env:TEMP "douyin-copilot-install.ps1"
irm https://raw.githubusercontent.com/PhilRobinluo/douyin-cli-copilot/main/install.ps1 -OutFile $s
& $s -WithOfficialCli
```

### Try Everything Offline in 10 Seconds
```bash
python3 scripts/dy.py doctor --demo
python3 scripts/dy.py radar --demo --anonymize
python3 scripts/dy.py autopsy --demo --anonymize
python3 scripts/dy.py guard --demo --anonymize
python3 scripts/dy.py review --demo
python3 scripts/dy.py avatar status --demo
python3 scripts/dy.py avatar agent-check --demo
```

## License

[MIT](LICENSE) — Copyright (c) 2026 PhilRobinluo
