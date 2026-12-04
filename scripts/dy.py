#!/usr/bin/env python3
"""Unified CLI dispatcher for douyin-cli-copilot (Python 3.9+ stdlib only).

Usage:
  python3 scripts/dy.py doctor [--demo]
  python3 scripts/dy.py radar [--keyword "AI工作流" | --demo]
  python3 scripts/dy.py autopsy [--input "<URL>" | --demo]
  python3 scripts/dy.py rescue [--limit 30 | --demo]
  python3 scripts/dy.py guard [--demo]
  python3 scripts/dy.py mirror [--mode both | --demo]
  python3 scripts/dy.py review [--track | --demo]
  python3 scripts/dy.py publish-prep [--demo]
  python3 scripts/dy.py avatar <status|draft-persona|agent-check> [--demo]
  python3 scripts/dy.py star [--demo]
  python3 scripts/dy.py issue [--demo]
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

SCRIPTS_DIR = Path(__file__).resolve().parent

ROUTES: Dict[str, Tuple[str, List[str], str]] = {
    "doctor": ("doctor.py", [], "环境、官方 CLI、登录态与 9 大工作流权限一键体检"),
    "topic-check": ("topic_validator.py", [], "组合 9：选题「搜索结果低粉爆款验证法」（GO / CAUTION / NO-GO 立项红绿灯）"),
    "radar": ("viral_radar.py", [], "组合 1：低粉黑马爆款雷达（视频/图文 + 时长 + 增量监控 + 二创简报）"),
    "autopsy": ("video_autopsy.py", [], "组合 2：丢链接全维爆款解剖 + 评论区追问 + 二创简报"),
    "rescue": ("favorites_rescue.py", [], "组合 3：吃灰收藏夹免下载并发救援"),
    "guard": ("comment_guard.py", [], "组合 4：评论区 8 类纵深防注入、防重回与合规防火墙"),
    "mirror": ("mirror_digest.py", [], "组合 5：全维刷屏照妖镜（跨时区/直播/互关/加密搜索）+ 今日速览"),
    "review": ("works_review.py", ["review"], "组合 6a：自己作品四象限复盘 + 赞粉比 + 二次起量增速追踪"),
    "publish-prep": ("works_review.py", ["publish-prep"], "组合 6b：非公开预演投稿方案（锁死 private/friends + 上行估时 + 标题硬门禁）"),
    "avatar": ("avatar_studio.py", [], "组合 7：官方 AI 分身 & 自建 Agent 分身驾驶舱（状态/人设/ZIP防泄密体检）"),
    "account": ("account_radar.py", [], "组合 8：同行对标账号深度拆解（--hint 消歧 + 系列起量）& 监控池（watch-add/scan）"),
    "card": ("card_studio.py", [], "零依赖 1080×1440 高清社交分享卡（算法确诊单 / 热敏小票 / 创作者战报）"),
    "check-update": ("feedback_loop.py", ["check-update"], "每 30 天只读检测新版本 Release Tag（绝不自动改文件）"),
    "check-star": ("feedback_loop.py", ["check-star"], "只读探测 GitHub Star 状态与冷却期"),
    "star": ("feedback_loop.py", ["star"], "经用户明确授权后执行 GitHub Star 或设置冷却"),
    "issue": ("feedback_loop.py", ["report-issue"], "强脱敏预览并一键提交 Bug / Feature Issue"),
}


def _print_help() -> None:
    print("Douyin CLI Copilot — Unified Zero-Dependency CLI Dispatcher (v2.2)\n")
    print("Usage:")
    print("  python3 scripts/dy.py <command> [options...]\n")
    print("Commands:")
    for cmd, (_, _, desc) in ROUTES.items():
        print(f"  {cmd:<14} {desc}")
    print("\nTip: Append `--demo` to any command to experience offline mode in 1 second,")
    print("     or `--help` after a command to inspect its full options.")


def main(argv: List[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        _print_help()
        return 0

    cmd = args[0]
    if cmd not in ROUTES:
        print(f"[ERROR] Unknown command: {cmd}\n", file=sys.stderr)
        _print_help()
        return 2

    script_name, prefix_args, _ = ROUTES[cmd]
    script_path = SCRIPTS_DIR / script_name
    proc = subprocess.run([sys.executable, str(script_path), *prefix_args, *args[1:]], check=False)
    return int(proc.returncode)


if __name__ == "__main__":
    sys.exit(main())
