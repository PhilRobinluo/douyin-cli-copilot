#!/usr/bin/env python3
"""Environment, official CLI, auth status & per-combo scope preflight doctor (stdlib only)."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from dy_common import (
    OFFICIAL_INSTALL_GUIDE_URL,
    DouyinCLIError,
    print_error_and_exit,
    resolve_cli_bin,
    run_cli,
    sanitize_text,
)

COMBO_SCOPE_MATRIX: List[Tuple[str, str, List[str]]] = [
    (
        "组合 1 · 低粉黑马雷达 (viral_radar)",
        "scripts/viral_radar.py",
        ["aweme.dy.search_v3", "user.video.engagement.records", "aweme.discover.search_v3", "user.video.list.info"],
    ),
    (
        "组合 2 · 爆款全维解剖 (video_autopsy)",
        "scripts/video_autopsy.py",
        ["user.video.engagement.records", "user.video.list.info", "aweme.discover.search_v3"],
    ),
    (
        "组合 3 · 吃灰收藏救援 (favorites_rescue)",
        "scripts/favorites_rescue.py",
        ["user.video.engagement.records"],
    ),
    (
        "组合 4 · 评论防注入守护 (comment_guard)",
        "scripts/comment_guard.py",
        ["user.video.list.info"],
    ),
    (
        "组合 5 · 刷屏照妖镜/速览 (mirror_digest)",
        "scripts/mirror_digest.py",
        ["user.video.engagement.records", "user.following.list", "aweme.dy.search_v3"],
    ),
    (
        "组合 6 · 作品复盘与预演 (works_review)",
        "scripts/works_review.py",
        ["user.video.list.info"],
    ),
    (
        "组合 7 · AI 分身驾驶舱 (avatar_studio)",
        "scripts/avatar_studio.py",
        ["aweme_ai.avatar.openapi_profile", "aweme_ai.avatar.openapi_biz", "aweme_ai.avatar.manage"],
    ),
    (
        "组合 8 · 同行对标账号拆解 & 监控池 (account_radar)",
        "scripts/account_radar.py",
        ["aweme.discover.search_v3", "aweme.dy.search_v3", "user.video.engagement.records"],
    ),
    (
        "组合 9 · 选题搜索低粉爆款验证 (topic_validator)",
        "scripts/topic_validator.py",
        ["aweme.discover.search_v3", "aweme.dy.search_v3", "user.video.engagement.records"],
    ),
]


def _get_cli_version(cli_bin: str) -> str:
    try:
        proc = subprocess.run([cli_bin, "--version"], capture_output=True, text=True, timeout=15, check=False)
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0] if out else "unknown"
    except Exception:
        return "unknown"


def _check_cli_update(cli_bin: str) -> Optional[Dict[str, Any]]:
    try:
        proc = subprocess.run(
            [cli_bin, "self", "update", "--check"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip()
        return {
            "checked": True,
            "exit_code": proc.returncode,
            "summary": sanitize_text(raw[:240]) if raw else "no update output",
        }
    except Exception as exc:
        return {"checked": False, "summary": sanitize_text(str(exc)[:180])}


def _evaluate_combos(
    cli_found: bool,
    credential_status: str,
    requested_scopes: List[str],
    missing_scopes: List[str],
) -> List[Dict[str, Any]]:
    req_set = set(requested_scopes)
    miss_set = set(missing_scopes)
    rows: List[Dict[str, Any]] = []

    for label, script, needed in COMBO_SCOPE_MATRIX:
        if not cli_found:
            status = "DEMO_ONLY"
            note = "未安装官方 CLI，可先加 `--demo` 离线体验"
        elif credential_status in ("missing", "credentials_missing", "token_missing", "unauthenticated", "unknown"):
            status = "NEEDS_LOGIN"
            note = "尚未扫码登录，请走 auth login --begin / --complete"
        else:
            missing_for_combo = [s for s in needed if s in miss_set or (req_set and s not in req_set)]
            if missing_for_combo:
                status = "MISSING_SCOPE"
                note = f"缺少 scope: {', '.join(missing_for_combo)}"
            elif credential_status == "expired":
                status = "READY_AUTO_REFRESH"
                note = "Access Token 已过期，scope 完整；下次调用将自动尝试续期，失败再扫码"
            else:
                status = "READY"
                note = "就绪，可直接运行"
        rows.append({"combo": label, "script": script, "status": status, "note": note})
    return rows


def run_doctor(args: argparse.Namespace) -> Dict[str, Any]:
    os_name = platform.system()
    os_summary = f"{os_name} {platform.release()} ({platform.machine()})"
    py_ver = platform.python_version()
    gh_available = bool(shutil.which("gh"))

    if args.demo:
        combos = _evaluate_combos(
            cli_found=True,
            credential_status="valid",
            requested_scopes=[
                "aweme.dy.search_v3",
                "user.video.engagement.records",
                "aweme.discover.search_v3",
                "user.video.list.info",
                "user.following.list",
                "follower.count",
                "aweme_ai.avatar.openapi_profile",
                "aweme_ai.avatar.openapi_biz",
                "aweme_ai.avatar.manage",
            ],
            missing_scopes=[],
        )
        return {
            "mode": "demo",
            "environment": {"os": os_summary, "python": py_ver, "gh_cli": gh_available},
            "cli": {"installed": True, "path": "~/.local/bin/douyin-open-cli", "version": "douyin-open-cli version 1.0.0 (demo)"},
            "auth": {
                "logged_in": True,
                "credential_status": "valid",
                "expires_at": "2099-01-01T00:00:00+08:00",
                "reauthorization_required": False,
                "missing_scopes_count": 0,
                "missing_scopes": [],
            },
            "update": {"checked": False, "summary": "Demo mode"},
            "combos": combos,
            "next_steps": ["全部 8 大工作流已就绪；离线体验可随时追加 `--demo`。"],
        }

    cli_bin = resolve_cli_bin()
    cli_info: Dict[str, Any] = {
        "installed": bool(cli_bin),
        "path": sanitize_text(cli_bin) if cli_bin else "",
        "version": _get_cli_version(cli_bin) if cli_bin else "not-installed",
    }

    auth_info: Dict[str, Any] = {
        "logged_in": False,
        "credential_status": "unknown",
        "expires_at": "",
        "reauthorization_required": True,
        "missing_scopes_count": 0,
        "missing_scopes": [],
    }
    requested_scopes: List[str] = []
    next_steps: List[str] = []
    update_info: Optional[Dict[str, Any]] = None

    if not cli_bin:
        auth_info["credential_status"] = "cli_missing"
        if os_name == "Windows":
            next_steps.append(
                "安装官方 CLI（Windows PowerShell）：参考 references/install-and-auth.md 运行官方 install.ps1 -AddToPath"
            )
        else:
            next_steps.append(
                "安装官方 CLI（macOS/Linux）：参考 references/install-and-auth.md 或运行 install.sh --with-official-cli"
            )
        next_steps.append("未装官方 CLI 前，所有脚本均支持追加 `--demo` 离线体验。")
    else:
        try:
            payload = run_cli(["auth", "status"], timeout=20)
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            cred_status = str(data.get("credential_status") or ("valid" if data.get("logged_in") else "missing"))
            missing_scopes = list(data.get("missing_scopes") or [])
            requested_scopes = list(data.get("requested_scopes") or [])
            auth_info = {
                "logged_in": bool(data.get("logged_in")),
                "credential_status": cred_status,
                "expires_at": str(data.get("expires_at") or ""),
                "reauthorization_required": bool(data.get("reauthorization_required")),
                "missing_scopes_count": len(missing_scopes),
                "missing_scopes": missing_scopes,
                "open_id_present": bool(data.get("open_id")),
            }
            if cred_status == "expired" and not missing_scopes:
                next_steps.append(
                    "本地 Access Token 已过期但 scope 完整：官方 CLI 在下次业务请求前会自动尝试续期；仅在返回 AUTH_REQUIRED 时再扫码重登，勿盲目 auth logout。"
                )
            elif not auth_info["logged_in"]:
                next_steps.append(
                    "尚未完成扫码登录：Agent 请走非阻塞流 `douyin-open-cli auth login --begin`，展示合规文案与返回的 qr_image_path PNG，待用户确认后串行执行 `douyin-open-cli auth login --complete`。"
                )
            elif missing_scopes:
                next_steps.append(
                    f"检测到缺失 scope（{len(missing_scopes)} 项）：若目标工作流受影响，按 references/install-and-auth.md 补充授权。"
                )
            else:
                next_steps.append("官方 CLI 与授权状态健康，全部 9 大工作流可直接运行。")
        except DouyinCLIError as exc:
            auth_info["credential_status"] = "error"
            auth_info["error"] = sanitize_text(str(exc))
            next_steps.append(f"读取授权状态异常：{sanitize_text(str(exc))}。如在受限沙箱无法访问 Keychain，请参考 references/install-and-auth.md 配置 DOUYIN_OPEN_CLI_AUTH_DIR。")

        if args.check_update:
            update_info = _check_cli_update(cli_bin)
            if os_name == "Windows":
                next_steps.append("提示：Windows 暂不支持 `douyin-open-cli self update`，升级请重跑官方 `install.ps1 -Force -AddToPath`。")

    combos = _evaluate_combos(
        cli_found=bool(cli_bin),
        credential_status=auth_info["credential_status"],
        requested_scopes=requested_scopes,
        missing_scopes=auth_info["missing_scopes"],
    )

    return {
        "mode": "live",
        "environment": {"os": os_summary, "python": py_ver, "gh_cli": gh_available},
        "cli": cli_info,
        "auth": auth_info,
        "update": update_info,
        "combos": combos,
        "install_guide_ref": "references/install-and-auth.md",
        "official_guide_url": OFFICIAL_INSTALL_GUIDE_URL,
        "next_steps": next_steps,
    }


def render_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 体检]"
    env = rep["environment"]
    cli = rep["cli"]
    auth = rep["auth"]

    lines = [
        f"# Douyin CLI Copilot 环境与权限体检报告 {mode_tag}",
        "",
        "## 一、基础环境",
        "",
        f"- **操作系统**：`{env['os']}` | **Python**：`{env['python']}` | **GitHub CLI (`gh`)**：{'已安装' if env['gh_cli'] else '未安装（不影响业务，仅影响一键点星/提 Issue）'}",
        f"- **官方 `douyin-open-cli`**：{'已安装' if cli['installed'] else '未安装'}"
        + (f"（`{cli['version']}`，路径：`{cli['path']}`）" if cli["installed"] else ""),
        f"- **登录与票据状态**：`{auth['credential_status']}`"
        + (f"（过期时间：`{auth['expires_at']}`）" if auth.get("expires_at") else "")
        + f" | 缺失 Scope：`{auth['missing_scopes_count']}` 项",
    ]

    if rep.get("update"):
        lines.append(f"- **官方 CLI 更新检测**：{rep['update'].get('summary', '-')}")

    lines.extend(["", "## 二、9 大工作流可用性矩阵", "", "| 工作流 | 脚本 | 状态 | 说明 |", "| :--- | :--- | :--- | :--- |"])
    for row in rep["combos"]:
        lines.append(f"| {row['combo']} | `{row['script']}` | `{row['status']}` | {row['note']} |")

    lines.extend(["", "## 三、建议下一步", ""])
    for step in rep["next_steps"]:
        lines.append(f"- {step}")
    lines.append("- 完整跨平台安装、Agent 扫码弹图规范与沙箱兜底见 `references/install-and-auth.md`。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Preflight doctor: check douyin-open-cli, auth status, scopes, and workflow readiness."
    )
    parser.add_argument("--check-update", action="store_true", help="Also run `douyin-open-cli self update --check`")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    parser.add_argument("--demo", action="store_true", help="Run offline synthetic doctor check")
    args = parser.parse_args()

    try:
        rep = run_doctor(args)
        print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
