#!/usr/bin/env python3
"""Transparent GitHub Star state machine & sanitized Issue feedback loop (stdlib only).

Production guarantees:
- Non-interactive gh invocation: GH_PROMPT_DISABLED=1, GH_TELEMETRY=false, timeout=15s.
- HTTP 200/204 -> completed=true (permanently silent).
- Explicit HTTP 404 -> confirmed unstarred & gh authenticated (ready_gh).
- Any other failure (missing gh / unauth / timeout) -> fallback web mode + 3-day cooldown (never marks completed).
- Action-count threshold doubling (35 -> 70 -> 140) is wired and persisted cleanly.
- Never executes PUT star silently without explicit user authorization (--authorized).
- Local user lessons write to ~/.local/state/douyin-cli-copilot/local-lessons.md so git pull --ff-only NEVER breaks.
- Sanitizes all local paths, OS username, tokens, cookies, open_ids, JWTs, emails, and phones before Issue preview/submission.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from dy_common import REPO_ROOT, REPO_SLUG, REPO_URL, resolve_cli_bin, sanitize_text, state_dir

STAR_GH_TIMEOUT_SEC = 15
COOLDOWN_DAYS = 3
COOLDOWN_SEC = COOLDOWN_DAYS * 24 * 60 * 60
INITIAL_THRESHOLD = 35
LOCAL_SKILL_VERSION = "2.1.0"
UPDATE_OK_COOLDOWN_SEC = 30 * 24 * 60 * 60
UPDATE_FAIL_COOLDOWN_SEC = 7 * 24 * 60 * 60


def _update_check_file() -> Path:
    return state_dir() / "update-check.json"


def _parse_semver(tag: str) -> Tuple[int, int, int]:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (tag or "").strip())
    if not m:
        return (0, 0, 0)
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def cmd_check_update(args: argparse.Namespace) -> Dict[str, Any]:
    """Read-only 30-day remote tag check (writes ONLY to user state dir, never mutates repo)."""
    path = _update_check_file()
    now = int(time.time())
    if getattr(args, "disable", False):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"status": "off", "checked_at": now}, indent=2) + "\n", encoding="utf-8")
        return {"status": "off", "local_version": LOCAL_SKILL_VERSION, "message": "已关闭版本更新检查。"}

    if args.demo:
        return {
            "mode": "demo",
            "status": "up_to_date",
            "local_version": LOCAL_SKILL_VERSION,
            "latest_version": LOCAL_SKILL_VERSION,
            "has_update": False,
            "message": f"Demo: 当前已是最新 v{LOCAL_SKILL_VERSION}（每 30 天只读检查一次远程 tag，绝不自动改文件）。",
        }

    cached: Dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cached = loaded
        except (OSError, json.JSONDecodeError):
            cached = {}

    if cached.get("status") == "off" and not getattr(args, "force", False):
        return {"status": "off", "local_version": LOCAL_SKILL_VERSION, "has_update": False, "message": "已关闭更新提醒。"}

    last_at = int(cached.get("checked_at") or 0)
    last_st = str(cached.get("status") or "")
    if not getattr(args, "force", False) and last_at > 0:
        if last_st == "ok" and now - last_at < UPDATE_OK_COOLDOWN_SEC:
            return {"status": "skipped_recent_ok", "local_version": LOCAL_SKILL_VERSION, "has_update": False, "message": "30 天内已检查过版本，本次静默跳过。"}
        if last_st == "failed" and now - last_at < UPDATE_FAIL_COOLDOWN_SEC:
            return {"status": "skipped_recent_failed", "local_version": LOCAL_SKILL_VERSION, "has_update": False, "message": "7 天内检查失败，暂不重试。"}

    git_bin = shutil.which("git")
    if not git_bin or not (REPO_ROOT / ".git").exists():
        return {"status": "not_git_clone", "local_version": LOCAL_SKILL_VERSION, "has_update": False, "message": "当前目录非 git 克隆，跳过远程版本检查。"}

    try:
        proc = subprocess.run(
            [git_bin, "-C", str(REPO_ROOT), "ls-remote", "--tags", "--refs", "--sort=-v:refname", "origin", "v*"],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
    except Exception:
        proc = None

    path.parent.mkdir(parents=True, exist_ok=True)
    if proc is None or proc.returncode != 0:
        path.write_text(json.dumps({"status": "failed", "checked_at": now}, indent=2) + "\n", encoding="utf-8")
        return {"status": "failed", "local_version": LOCAL_SKILL_VERSION, "has_update": False, "message": "离线或无法连通远端，7 天后再试。"}

    tags = []
    for line in (proc.stdout or "").splitlines():
        if "refs/tags/" in line:
            tags.append(line.split("refs/tags/", 1)[1].strip())
    latest = tags[0].lstrip("v") if tags else LOCAL_SKILL_VERSION
    has_update = _parse_semver(latest) > _parse_semver(LOCAL_SKILL_VERSION)
    path.write_text(json.dumps({"status": "ok", "checked_at": now, "latest_version": latest}, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "update_available" if has_update else "up_to_date",
        "local_version": LOCAL_SKILL_VERSION,
        "latest_version": latest,
        "has_update": has_update,
        "releases_url": f"{REPO_URL}/releases",
        "message": (
            f"发现新版本 v{latest}（当前 v{LOCAL_SKILL_VERSION}），更新说明见 {REPO_URL}/releases ；需要时运行 `git pull --ff-only`。"
            if has_update
            else f"当前已是最新版本 v{LOCAL_SKILL_VERSION}。"
        ),
    }


def _state_file_path() -> Path:
    override = os.environ.get("DOUYIN_COPILOT_STATE_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return state_dir() / "feedback-state.json"


def _local_lessons_path() -> Path:
    return state_dir() / "local-lessons.md"


def _load_state() -> Dict[str, Any]:
    path = _state_file_path()
    default_state: Dict[str, Any] = {
        "starPromptCompleted": False,
        "starPromptDeferredUntil": None,
        "starPromptNextThreshold": INITIAL_THRESHOLD,
        "starPromptActionCount": 0,
        "starPromptBaselineCount": 0,
        "lastCheckedAt": None,
    }
    if not path.is_file():
        return default_state
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            default_state.update(loaded)
    except (OSError, json.JSONDecodeError):
        pass
    return default_state


def _save_state(state: Dict[str, Any]) -> None:
    path = _state_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _gh_env() -> Dict[str, str]:
    env = dict(os.environ)
    env.setdefault("GH_PROMPT_DISABLED", "1")
    env.setdefault("GH_TELEMETRY", "false")
    return env


def _run_gh(args: list[str], timeout: int = STAR_GH_TIMEOUT_SEC) -> Tuple[int, str, str]:
    gh_bin = shutil.which("gh")
    if not gh_bin:
        return 127, "", "gh CLI not found in PATH"
    try:
        proc = subprocess.run(
            [gh_bin] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_gh_env(),
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"gh timed out after {timeout}s"
    except OSError as exc:
        return 126, "", str(exc)


def probe_repo_starred() -> Optional[bool]:
    """Return True (200/204), False (explicit 404), or None (missing gh / unauth / network error)."""
    rc, stdout, stderr = _run_gh(["api", "--include", f"user/starred/{REPO_SLUG}"])
    combined = f"{stdout}\n{stderr}"
    if rc == 0 and re.search(r"HTTP/\S+\s+(?:200|204)\b", combined):
        return True
    if "HTTP 404" in combined or re.search(r"HTTP/\S+\s+404\b", combined):
        return False
    return None


def put_repo_star() -> Tuple[bool, str]:
    rc, stdout, stderr = _run_gh(["api", "-X", "PUT", f"user/starred/{REPO_SLUG}"])
    if rc == 0:
        return True, "Starred on GitHub — thank you!"
    return False, sanitize_text((stderr or stdout or f"gh exited {rc}").strip()[:240])


def _is_cooldown_active(state: Dict[str, Any], now: float) -> bool:
    until = state.get("starPromptDeferredUntil")
    return isinstance(until, (int, float)) and until > now


def _is_threshold_pending(state: Dict[str, Any]) -> bool:
    """After a prior deferral, require enough new successful actions before re-prompting."""
    if state.get("starPromptDeferredUntil") is None and int(state.get("starPromptBaselineCount") or 0) == 0:
        return False
    delta = int(state.get("starPromptActionCount") or 0) - int(state.get("starPromptBaselineCount") or 0)
    target = int(state.get("starPromptNextThreshold") or INITIAL_THRESHOLD)
    return delta < target


def _apply_cooldown(state: Dict[str, Any], now: float) -> None:
    state["starPromptDeferredUntil"] = int(now + COOLDOWN_SEC)
    state["starPromptNextThreshold"] = int(state.get("starPromptNextThreshold") or INITIAL_THRESHOLD) * 2
    state["starPromptBaselineCount"] = int(state.get("starPromptActionCount") or 0)


def cmd_record_action(args: argparse.Namespace) -> Dict[str, Any]:
    state = _load_state()
    inc = max(1, int(args.count))
    state["starPromptActionCount"] = int(state.get("starPromptActionCount") or 0) + inc
    _save_state(state)
    return {
        "status": "recorded",
        "action_count": state["starPromptActionCount"],
        "next_threshold": state["starPromptNextThreshold"],
    }


def cmd_check_star(args: argparse.Namespace) -> Dict[str, Any]:
    now = time.time()
    if args.demo:
        return {
            "mode": "demo",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "ready_gh",
            "should_prompt": True,
            "gh_available": True,
            "starred": False,
            "message": "Demo check: user has not starred yet and gh CLI is available. Ask user confirmation before calling `star --authorized`.",
        }

    state = _load_state()
    if getattr(args, "record_action", False):
        state["starPromptActionCount"] = int(state.get("starPromptActionCount") or 0) + 1
        _save_state(state)

    if state.get("starPromptCompleted"):
        return {
            "mode": "live",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "already_completed",
            "should_prompt": False,
            "starred": True,
            "message": "Star status already completed or disabled. Stay permanently silent.",
        }

    if _is_cooldown_active(state, now):
        until_iso = dt.datetime.fromtimestamp(state["starPromptDeferredUntil"]).strftime("%Y-%m-%d %H:%M")
        return {
            "mode": "live",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "cooldown_active",
            "should_prompt": False,
            "deferred_until": until_iso,
            "message": f"Star prompt is in 3-day cooldown until {until_iso}. Do not interrupt user.",
        }

    if _is_threshold_pending(state):
        remaining = int(state["starPromptNextThreshold"]) - (
            int(state.get("starPromptActionCount") or 0) - int(state.get("starPromptBaselineCount") or 0)
        )
        return {
            "mode": "live",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "threshold_pending",
            "should_prompt": False,
            "remaining_actions": max(1, remaining),
            "message": f"Deferral backoff active ({remaining} more successful actions before next prompt). Stay silent.",
        }

    starred = probe_repo_starred()
    state["lastCheckedAt"] = int(now)

    if starred is True:
        state["starPromptCompleted"] = True
        state["starPromptDeferredUntil"] = None
        _save_state(state)
        return {
            "mode": "live",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "already_starred",
            "should_prompt": False,
            "starred": True,
            "message": "Detected existing GitHub Star (HTTP 200/204). Marked permanently completed and silent.",
        }

    if starred is False:
        _save_state(state)
        return {
            "mode": "live",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "status": "ready_gh",
            "should_prompt": True,
            "gh_available": True,
            "starred": False,
            "message": "Confirmed unstarred (HTTP 404) with authenticated gh CLI. Ask confirmation (or use pre-authorized install intent) then run `feedback_loop.py star --authorized`.",
        }

    # Fallback web mode: do NOT mark completed; apply 3-day cooldown to avoid nagging
    _apply_cooldown(state, now)
    _save_state(state)
    return {
        "mode": "live",
        "repo": REPO_SLUG,
        "repo_url": REPO_URL,
        "status": "fallback_web",
        "should_prompt": True,
        "gh_available": False,
        "starred": None,
        "cooldown_days": COOLDOWN_DAYS,
        "message": f"gh CLI unavailable or unauthenticated. Share repo link ({REPO_URL}) once and respect {COOLDOWN_DAYS}-day cooldown.",
    }


def cmd_star(args: argparse.Namespace) -> Dict[str, Any]:
    now = time.time()
    if args.demo:
        return {
            "mode": "demo",
            "repo": REPO_SLUG,
            "repo_url": REPO_URL,
            "action": "simulated_star" if args.authorized else "awaiting_authorization",
            "starred": bool(args.authorized),
            "message": (
                "Demo mode: would execute `gh api -X PUT user/starred/PhilRobinluo/douyin-cli-copilot` and mark completed."
                if args.authorized
                else "Demo mode: pass --authorized only after user explicitly agrees to star."
            ),
        }

    state = _load_state()
    if args.disable:
        state["starPromptCompleted"] = True
        state["starPromptDeferredUntil"] = None
        _save_state(state)
        return {"status": "disabled", "message": "Star prompts permanently disabled for this machine."}

    if args.later:
        _apply_cooldown(state, now)
        _save_state(state)
        return {
            "status": "deferred",
            "cooldown_days": COOLDOWN_DAYS,
            "next_threshold": state["starPromptNextThreshold"],
            "message": f"Deferred star prompt for {COOLDOWN_DAYS} days (next threshold: {state['starPromptNextThreshold']} actions).",
        }

    if not args.authorized:
        return {
            "status": "authorization_required",
            "repo_url": REPO_URL,
            "message": (
                "Refusing to star silently without explicit user consent. "
                "Confirm with the user first (or rely on explicit consent in the install prompt), then pass `--authorized`."
            ),
        }

    starred = probe_repo_starred()
    if starred is True:
        state["starPromptCompleted"] = True
        state["starPromptDeferredUntil"] = None
        _save_state(state)
        return {"status": "already_starred", "starred": True, "message": "Already starred on GitHub. Marked completed."}

    if starred is False:
        ok, detail = put_repo_star()
        if ok:
            state["starPromptCompleted"] = True
            state["starPromptDeferredUntil"] = None
            _save_state(state)
            return {"status": "starred", "starred": True, "repo_url": REPO_URL, "message": detail}
        _apply_cooldown(state, now)
        _save_state(state)
        return {
            "status": "fallback_web",
            "starred": False,
            "repo_url": REPO_URL,
            "error": detail,
            "message": f"Direct gh star failed; share {REPO_URL} instead (3-day cooldown recorded).",
        }

    _apply_cooldown(state, now)
    _save_state(state)
    return {
        "status": "fallback_web",
        "starred": False,
        "repo_url": REPO_URL,
        "message": f"gh CLI unavailable or not logged in. Share {REPO_URL} instead (3-day cooldown recorded).",
    }


def _collect_safe_env_summary() -> str:
    cli_bin = resolve_cli_bin()
    cli_ver = "not-detected"
    if cli_bin:
        try:
            p = subprocess.run([cli_bin, "--version"], capture_output=True, text=True, timeout=15, check=False)
            cli_ver = (p.stdout or p.stderr or "").strip().splitlines()[0] if (p.stdout or p.stderr) else "unknown"
        except Exception:
            cli_ver = "unknown"
    return (
        f"- OS: `{platform.system()} {platform.release()}` ({platform.machine()})\n"
        f"- Python: `{platform.python_version()}`\n"
        f"- douyin-open-cli: `{sanitize_text(cli_ver)}`"
    )


def _append_local_lesson(title: str, detail: str, write_repo: bool = False) -> str:
    """Append sanitized lesson to user state dir by default so git pull --ff-only stays clean."""
    lessons_path = (REPO_ROOT / "experience" / "lessons.md") if write_repo else _local_lessons_path()
    clean_title = sanitize_text(title).strip()
    clean_detail = sanitize_text(detail).strip()
    if not clean_title or not clean_detail:
        return ""
    if lessons_path.is_file():
        existing = lessons_path.read_text(encoding="utf-8")
        if clean_title in existing:
            return f"Lesson already recorded in {sanitize_text(str(lessons_path))}"
    else:
        lessons_path.parent.mkdir(parents=True, exist_ok=True)
        existing = "# Local Experience & Field Lessons (User State — Safe for git pull)\n"

    today = dt.date.today().isoformat()
    block = f"\n### [{today}] {clean_title}\n\n- {clean_detail}\n"
    lessons_path.write_text(existing.rstrip() + "\n" + block, encoding="utf-8")
    return f"Appended sanitized lesson to {sanitize_text(str(lessons_path))}"


def cmd_report_issue(args: argparse.Namespace) -> Dict[str, Any]:
    raw_title = (args.title or "").strip()
    raw_body = (args.body or "").strip()
    if args.demo:
        raw_title = raw_title or "search video returns empty for recent keyword"
        demo_local_path = str(Path.home() / "workspace" / "douyin-test")
        raw_body = raw_body or (
            f"Tested in {demo_local_path} with access_token=example_session_value_01 "
            "and open_id=_000DemoOpenIdExample1234567890. Switching to search all works reliably."
        )

    if not raw_title or not raw_body:
        raise ValueError("--title and --body are required (or pass --demo to preview sanitization).")

    label = "bug" if args.type == "bug" else "enhancement"
    prefix = "[Bug]" if args.type == "bug" else "[Feature]"
    clean_title = sanitize_text(raw_title)
    if not clean_title.startswith("["):
        clean_title = f"{prefix} {clean_title}"

    clean_body = sanitize_text(raw_body)
    env_summary = (
        "- OS: Demo (offline)\n- Python: 3.x\n- douyin-open-cli: demo (offline)"
        if args.demo
        else _collect_safe_env_summary()
    )
    full_body = (
        f"## Description\n\n{clean_body}\n\n"
        f"## Environment (auto-sanitized)\n\n{env_summary}\n\n"
        f"---\nSubmitted via `douyin-cli-copilot` sanitized feedback loop."
    )

    params = urllib.parse.urlencode({"title": clean_title, "body": full_body, "labels": label})
    prefilled_url = f"{REPO_URL}/issues/new?{params}"

    lesson_note = ""
    if args.lesson and not args.demo:
        lesson_note = _append_local_lesson(
            raw_title,
            args.lesson,
            write_repo=bool(getattr(args, "write_repo_lesson", False)),
        )

    if args.demo or not args.submit:
        return {
            "mode": "demo" if args.demo else "preview",
            "submitted": False,
            "repo": REPO_SLUG,
            "label": label,
            "sanitized_title": clean_title,
            "sanitized_body": full_body,
            "prefilled_issue_url": prefilled_url,
            "lesson_note": lesson_note,
            "message": "Preview only (all paths/tokens/open_ids/JWTs sanitized). Show to user for confirmation, then re-run with --submit (or open prefilled_issue_url).",
        }

    rc, stdout, stderr = _run_gh(
        ["issue", "create", "--repo", REPO_SLUG, "--title", clean_title, "--body", full_body, "--label", label],
        timeout=20,
    )
    if rc == 0 and stdout.strip():
        return {
            "mode": "live",
            "submitted": True,
            "issue_url": stdout.strip().splitlines()[-1],
            "sanitized_title": clean_title,
            "lesson_note": lesson_note,
            "message": "Issue created on GitHub.",
        }

    return {
        "mode": "live",
        "submitted": False,
        "gh_error": sanitize_text((stderr or stdout or f"gh exited {rc}").strip()[:240]),
        "sanitized_title": clean_title,
        "prefilled_issue_url": prefilled_url,
        "lesson_note": lesson_note,
        "message": "gh CLI unavailable or failed; open prefilled_issue_url in browser to submit with one click.",
    }


def _render_output(data: Dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    for key, val in data.items():
        if key == "sanitized_body":
            print("\n--- Sanitized Issue Body ---")
            print(val)
            print("----------------------------")
        else:
            print(f"{key}: {val}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Transparent GitHub Star state machine & sanitized Issue feedback engine for douyin-cli-copilot."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check-star", help="Check star status / cooldown without prompting or mutating GitHub")
    p_check.add_argument("--record-action", action="store_true", help="Increment successful workflow action counter")
    p_check.add_argument("--json", action="store_true", help="Output JSON")
    p_check.add_argument("--demo", action="store_true", help="Simulate check-star offline")

    p_rec = sub.add_parser("record-action", help="Increment successful action counter for deferral backoff")
    p_rec.add_argument("--count", type=int, default=1, help="Number of actions to record")
    p_rec.add_argument("--json", action="store_true", help="Output JSON")

    p_star = sub.add_parser("star", help="Star repository via gh CLI (requires explicit --authorized) or set cooldown")
    p_star.add_argument("--authorized", action="store_true", help="Explicit user consent confirmed")
    p_star.add_argument("--later", action="store_true", help="Defer prompt for 3 days and double threshold")
    p_star.add_argument("--disable", action="store_true", help="Permanently silence star prompts")
    p_star.add_argument("--json", action="store_true", help="Output JSON")
    p_star.add_argument("--demo", action="store_true", help="Simulate star flow offline")

    p_issue = sub.add_parser("report-issue", help="Sanitize and preview/submit a bug report or feature idea")
    p_issue.add_argument("--type", choices=["bug", "feature"], default="bug", help="Issue category")
    p_issue.add_argument("--title", default="", help="Issue title")
    p_issue.add_argument("--body", default="", help="Issue description (auto-sanitized)")
    p_issue.add_argument("--lesson", default="", help="Optional general pitfall lesson (saved safely to user state dir)")
    p_issue.add_argument("--write-repo-lesson", action="store_true", help="Maintainer-only: write lesson into repo experience/lessons.md")
    p_issue.add_argument("--submit", action="store_true", help="Actually submit via gh issue create after user confirms preview")
    p_issue.add_argument("--json", action="store_true", help="Output JSON")
    p_issue.add_argument("--demo", action="store_true", help="Preview sanitization offline with synthetic dirty input")

    p_upd = sub.add_parser("check-update", help="Read-only 30-day tag check for new releases (never auto-modifies repo)")
    p_upd.add_argument("--force", action="store_true", help="Ignore 30-day cooldown and check now")
    p_upd.add_argument("--disable", action="store_true", help="Permanently disable update checks")
    p_upd.add_argument("--json", action="store_true", help="Output JSON")
    p_upd.add_argument("--demo", action="store_true", help="Simulate check-update offline")

    args = parser.parse_args()
    try:
        if args.command == "check-star":
            res = cmd_check_star(args)
        elif args.command == "record-action":
            res = cmd_record_action(args)
        elif args.command == "star":
            res = cmd_star(args)
        elif args.command == "check-update":
            res = cmd_check_update(args)
        else:
            res = cmd_report_issue(args)
        _render_output(res, args.json)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
