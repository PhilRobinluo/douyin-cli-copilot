#!/usr/bin/env python3
"""Combo 7: Douyin Official AI Avatar & Self-Hosted Agent (high-code-avatar) Studio (stdlib only).

SAFETY HARD LINE:
- Read-only status dashboard, persona drafting & ZIP preflight security validator ONLY.
- Never silently activates scenarios, confirms legal agreements, or uploads/publishes code packages.
- Strictly redacts internal `voice_id` / `voice_ids` fields from user-facing output per official CLI guidelines.
- Scans self-hosted agent ZIP bundles for leaked secrets / .env / private keys BEFORE emitting upload commands.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from comment_guard import audit_video_title
from dy_common import (
    DouyinCLIError,
    clean_one_line,
    extract_hashtags_and_terms,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    print_error_and_exit,
    quote_for_shell,
    run_cli,
    unwrap_response,
)

MAX_ZIP_BYTES = 20 * 1024 * 1024  # 20 MiB exact official high-code-avatar code upload limit
MAX_B64_BYTES = 27_962_028

BIZ_LABELS: Dict[str, str] = {
    "comment": "评论",
    "format": "AI 聊天",
    "im_doppe_single_chat": "私聊",
}

VOICE_STATUS_LABELS: Dict[int, str] = {
    0: "未创建或未知",
    1: "生成中",
    2: "已完成（可用）",
    3: "生成失败",
    4: "视频提取中/已提取",
}

FORBIDDEN_ZIP_NAMES = re.compile(
    r"(?:^|/)(?:\.env(?:\.[^/]+)?|\.git/|id_rsa(?:\.pub)?|id_ed25519|credentials\.json|secrets?\.(?:json|ya?ml|toml|env)|.*\.pem|.*\.key|.*\.p12)$",
    re.IGNORECASE,
)

ZIP_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("PEM 私钥块", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("API Key / Token", re.compile(r"\b(?:github_pat_[A-Za-z0-9_]{16,}|(?:sk|ghp|gho|xoxb|xoxp)-[A-Za-z0-9_\-]{12,}|AKIA[0-9A-Z]{16})\b")),
    ("JWT 令牌", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("硬编码密钥赋值", re.compile(r"(?:client_secret|access_token|refresh_token|api_key|private_key)\s*[:=]\s*['\"][A-Za-z0-9_\-\.]{12,}['\"]", re.IGNORECASE)),
]


def _safe_call(args: List[str]) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        payload = run_cli(args, timeout=25)
        data, _ = unwrap_response(payload)
        return data, ""
    except DouyinCLIError as exc:
        return None, str(exc)


def _format_biz_scenarios(biz_data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    biz_list = list((biz_data or {}).get("BizIdList") or [])
    ext_list = set((biz_data or {}).get("ExternalBizIdList") or [])
    biz_set = set(biz_list)

    all_ids = ["comment", "format", "im_doppe_single_chat"]
    for extra in biz_list:
        if extra not in all_ids:
            all_ids.append(extra)

    rows: List[Dict[str, Any]] = []
    for bid in all_ids:
        active = bid in biz_set
        is_ext = active and (bid in ext_list)
        runtime = "用户自建场景 Agent 服务" if is_ext else ("抖音内部服务" if active else "未开通")
        rows.append(
            {
                "biz_id": bid,
                "name": BIZ_LABELS.get(bid, bid),
                "active": active,
                "external_agent": is_ext,
                "runtime": runtime,
            }
        )
    return rows


def run_status(args: argparse.Namespace) -> Dict[str, Any]:
    errors: Dict[str, str] = {}

    if args.demo:
        demo = load_demo_data().get("avatar_demo") or {}
        profile_data = demo.get("profile") or {}
        biz_data = demo.get("biz") or {}
        voice_data = demo.get("voice") or {}
        hc_data = demo.get("high_code") or {}
        pub_data = {"Publish": hc_data.get("Publish")} if hc_data.get("Publish") else {}
    else:
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_prof = pool.submit(_safe_call, ["avatar", "profile", "get"])
            f_biz = pool.submit(_safe_call, ["avatar", "biz", "list"])
            f_voice = pool.submit(_safe_call, ["avatar", "voice", "query"])
            f_hc = pool.submit(_safe_call, ["high-code-avatar", "get"])
            f_pub = pool.submit(_safe_call, ["high-code-avatar", "publish", "status"])

            profile_data, e1 = f_prof.result()
            biz_data, e2 = f_biz.result()
            voice_data, e3 = f_voice.result()
            hc_data, e4 = f_hc.result()
            pub_data, e5 = f_pub.result()

        for k, err in (("profile", e1), ("biz", e2), ("voice", e3), ("high_code", e4), ("publish_status", e5)):
            if err:
                errors[k] = err

    online_profile = clean_one_line(str((profile_data or {}).get("OnlineProfile") or ""), 240)
    scenarios = _format_biz_scenarios(biz_data)

    # Strictly omit internal voice_id / voice_ids per official Douyin Open CLI rules
    v_status_code = (voice_data or {}).get("generate_status")
    has_voice = bool((voice_data or {}).get("has_avatar_voice", False))
    voice_summary = {
        "has_avatar_voice": has_voice,
        "status_label": VOICE_STATUS_LABELS.get(v_status_code, "未查询到") if isinstance(v_status_code, int) else "未查询到",
        "resource_ready": bool(has_voice and v_status_code == 2),
    }

    publish_obj = (pub_data or {}).get("Publish") or (hc_data or {}).get("Publish") or {}
    pub_status = str(publish_obj.get("Status") or "NONE")
    hc_summary = {
        "exists": bool((hc_data or {}).get("Exists", False)),
        "has_template_url": bool((hc_data or {}).get("TemplateCodeURL")),
        "has_artifact_url": bool((hc_data or {}).get("CodeArtifactURL")),
        "publish_version": str(publish_obj.get("Version") or ""),
        "publish_status": pub_status,
        "publish_message": clean_one_line(str(publish_obj.get("Message") or ""), 120),
        "updated_at": format_ts(publish_obj.get("UpdatedAt")) if publish_obj.get("UpdatedAt") else "-",
        "ready_for_external_runtime": pub_status == "DEPLOYED",
    }

    return {
        "mode": "demo" if args.demo else "live",
        "online_profile": online_profile,
        "scenarios": scenarios,
        "voice": voice_summary,
        "self_hosted_agent": hc_summary,
        "errors": errors,
    }


def render_status_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [
        f"# 抖音 AI 分身 & 自建 Agent 驾驶舱 {mode_tag}",
        "",
        "## 一、在线人设与音色状态",
        "",
        f"- **在线人设**：{rep['online_profile'] or '（尚未配置或暂未读取到）'}",
        f"- **分身音色**：{rep['voice']['status_label']}（已保存可用音色：{'是' if rep['voice']['has_avatar_voice'] else '否'}；按官方规范已自动隐藏内部音色标识）",
        "",
        "## 二、三大场景开关与运行时（评论 / AI 聊天 / 私聊）",
        "",
        "| 场景 | 开通状态 | 当前运行时 |",
        "| :--- | :--- | :--- |",
    ]
    for s in rep["scenarios"]:
        state = "已开通" if s["active"] else "已关闭"
        lines.append(f"| {s['name']} (`{s['biz_id']}`) | {state} | {s['runtime']} |")

    hc = rep["self_hosted_agent"]
    lines.extend(
        [
            "",
            "## 三、用户自建场景 Agent 部署状态（`high-code-avatar`）",
            "",
            f"- **分身存在**：{'是' if hc['exists'] else '否'} | **官方模板可下载**：{'是' if hc['has_template_url'] else '否'} | **已上传代码包**：{'是' if hc['has_artifact_url'] else '否'}",
            f"- **最近部署状态**：`{hc['publish_status']}`"
            + (f"（版本：`{hc['publish_version']}`，更新时间：{hc['updated_at']}）" if hc["publish_version"] else ""),
            f"- **是否满足切外部运行时前置条件（`DEPLOYED`）**：{'满足' if hc['ready_for_external_runtime'] else '未满足（需先部署完成再切换场景）'}",
        ]
    )
    if hc["publish_message"]:
        lines.append(f"- **部署说明**：{hc['publish_message']}")

    if rep["errors"]:
        lines.extend(["", "## 部分接口提示", ""])
        for k, msg in rep["errors"].items():
            lines.append(f"- `{k}`：{msg}")

    return "\n".join(lines)


def run_draft_persona(args: argparse.Namespace) -> Dict[str, Any]:
    shell_style = getattr(args, "shell", "posix") or "posix"
    if args.demo:
        demo = load_demo_data()
        works = [normalize_pack_item(x) for x in (demo.get("my_works") or [])][: args.count]
    else:
        payload = run_cli(["video", "list", "--count", str(min(30, max(1, args.count)))])
        data, _ = unwrap_response(payload)
        works = [normalize_pack_item(x) for x in (data.get("AwemeList") or []) if isinstance(x, dict)]

    top_works = sorted(works, key=lambda w: -(w["digg_count"] + w["collect_count"] * 2))[:5]
    terms = extract_hashtags_and_terms([f"{w['title']} {w['desc']}" for w in top_works])
    top_tags = [t for t, _ in terms[:5]] or ["效率工具", "实战分享"]

    tone = (args.tone or "务实直白、讲大实话、少废话、不做营销引流").strip()
    draft = (
        f"我是一名专注{'、'.join(top_tags[:3])}的实战创作者。"
        f"说话风格：{tone}。"
        f"擅长结合具体案例拆解问题与避坑要点；遇到商务合作、版权维权或个人隐私问题会主动转交本人处理，绝不在评论或私聊中做站外导流。"
    )
    audit = audit_video_title(draft)
    q = lambda v: quote_for_shell(v, shell_style)

    commands = [
        "# 选项 A：已有分身，更新在线人设（先 --dry-run 确认，再改 --yes）",
        f"douyin-open-cli avatar profile update --profile {q(draft)} --dry-run",
        "",
        "# 选项 B：首次创建分身并自带确认人设（若返回 AGREEMENT_REQUIRED，先展示官方协议并获用户同意后执行 avatar agreement confirm --agreed --yes）",
        f"douyin-open-cli avatar create --async-generate-profile=false --profile {q(draft)} --dry-run",
    ]

    return {
        "mode": "demo" if args.demo else "live",
        "works_analyzed": len(works),
        "extracted_topics": top_tags,
        "persona_draft": draft,
        "compliance_passed": audit["passed"],
        "commands": commands,
    }


def render_draft_persona_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [
        f"# 抖音 AI 分身人设草稿（基于代表作提炼）{mode_tag}",
        "",
        f"- 分析代表作：**{rep['works_analyzed']}** 条 | 核心主题词：{' / '.join(f'`{t}`' for t in rep['extracted_topics'])}",
        f"- 合规自检：{'PASS' if rep['compliance_passed'] else 'WARN'}",
        "",
        "## 建议人设文本（请确认或按需修改后再提交）",
        "",
        f"> {rep['persona_draft']}",
        "",
        "## 预演命令（默认 `--dry-run`）",
        "",
        "```bash",
        *rep["commands"],
        "```",
    ]
    return "\n".join(lines)


def run_agent_check(args: argparse.Namespace) -> Dict[str, Any]:
    shell_style = getattr(args, "shell", "posix") or "posix"
    biz_id = getattr(args, "biz_id", "format") or "format"
    if biz_id not in BIZ_LABELS:
        raise DouyinCLIError(f"Unsupported --biz-id '{biz_id}'. Allowed: {', '.join(BIZ_LABELS.keys())}")

    blockers: List[str] = []
    warnings: List[str] = []
    file_count = 0
    size_bytes = 0
    b64_bytes = 0
    sha256_hex = ""
    zip_label = args.zip or "./dist/my-douyin-agent.zip"

    if args.demo and not args.zip:
        file_count = 14
        size_bytes = 1_842_000
        b64_bytes = int(((size_bytes + 2) // 3) * 4)
        sha256_hex = "demo_sha256_verified_clean"
    else:
        if not args.zip:
            raise DouyinCLIError("Missing --zip <path-to-agent.zip> (or pass --demo).")
        zp = Path(args.zip).expanduser()
        if not zp.is_file():
            raise DouyinCLIError(f"ZIP file not found: {args.zip}")

        raw_bytes = zp.read_bytes()
        size_bytes = len(raw_bytes)
        b64_bytes = len(base64.b64encode(raw_bytes))
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        zip_label = str(zp)

        if size_bytes == 0:
            blockers.append("ZIP 文件为空，无法上传。")
        if size_bytes > MAX_ZIP_BYTES:
            blockers.append(f"ZIP 大小 {size_bytes / (1024 * 1024):.2f} MiB 超过官方 20 MiB 硬上限，必须剔除 node_modules/虚拟环境或大资产。")
        if b64_bytes > MAX_B64_BYTES:
            blockers.append(f"Base64 编码体积 {b64_bytes} 字节超过官方上限 {MAX_B64_BYTES} 字节。")

        if not zipfile.is_zipfile(zp):
            blockers.append("目标文件不是合法 ZIP 压缩包。")
        else:
            with zipfile.ZipFile(zp, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    blockers.append(f"ZIP 包内文件损坏：{bad}")
                infos = [i for i in zf.infolist() if not i.is_dir()]
                file_count = len(infos)
                if file_count == 0:
                    blockers.append("ZIP 包内不包含任何文件。")

                for info in infos:
                    fname = info.filename
                    if fname.startswith("/") or ".." in Path(fname).parts:
                        blockers.append(f"检测到危险路径穿越条目：{fname}")
                        continue
                    if FORBIDDEN_ZIP_NAMES.search(fname):
                        blockers.append(f"严禁打包敏感/凭据/仓库目录文件：{fname}")
                        continue
                    # Scan reasonable-sized text files inside ZIP for hardcoded secrets
                    if info.file_size <= 512 * 1024:
                        try:
                            sample = zf.read(info)
                            if b"\x00" in sample[:1024]:
                                continue  # binary file
                            text = sample.decode("utf-8", errors="ignore")
                            for label, pat in ZIP_SECRET_PATTERNS:
                                if pat.search(text):
                                    blockers.append(f"代码包 `{fname}` 疑似包含硬编码凭据（{label}），已阻断上传以防泄密！")
                                    break
                        except Exception:
                            warnings.append(f"未能扫描文件：{fname}")

    passed = len(blockers) == 0
    q = lambda v: quote_for_shell(v, shell_style)

    if not passed:
        commands = [
            "# [BLOCKED] 自建 Agent 代码包未通过体积/结构/防泄密安全体检，已禁止生成上传与发布命令。",
            "# 请先清理上述阻断项并重新打包校验。",
        ]
    else:
        commands = [
            "# Step 1: 上传自建 Agent 代码包（先 --dry-run，确认后改 --yes 并保存返回的 CodeArtifactURL）",
            f"douyin-open-cli high-code-avatar code upload --file {q(zip_label)} --dry-run",
            "",
            "# Step 2: 发起异步云端发布（替换真实 CodeArtifactURL，保存返回的 Version / ReleaseID）",
            "douyin-open-cli high-code-avatar publish start --code-artifact-url '<STEP1_CODE_ARTIFACT_URL>' --dry-run",
            "",
            "# Step 3: 轮询部署进度，直到本次 Version 的 Publish.Status == DEPLOYED",
            "douyin-open-cli high-code-avatar publish status",
            "",
            f"# Step 4: 确认 DEPLOYED 后，将「{BIZ_LABELS[biz_id]}」场景切换/开通到自建 Agent 运行时",
            f"douyin-open-cli avatar biz runtime update --biz-id {biz_id} --is-douyin-cli-external-biz-id=true --dry-run",
        ]

    return {
        "mode": "demo" if args.demo else "live",
        "zip_path": zip_label,
        "target_scene": BIZ_LABELS[biz_id],
        "target_biz_id": biz_id,
        "file_count": file_count,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "max_mb": 20.0,
        "sha256": sha256_hex,
        "passed": passed,
        "blockers": blockers,
        "warnings": warnings,
        "commands": commands,
    }


def render_agent_check_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 体检]"
    verdict = "PASS（可进入上传预演）" if rep["passed"] else "BLOCK（发现硬阻断项，禁止上传）"
    lines = [
        f"# 自建场景 Agent 代码包（`high-code-avatar`）上传前安全体检 {mode_tag}",
        "",
        f"- **检测结论**：**{verdict}**",
        f"- **代码包**：`{rep['zip_path']}` | 文件数：{rep['file_count']} | 体积：`{rep['size_mb']} MiB / {rep['max_mb']} MiB`",
        f"- **目标场景**：{rep['target_scene']} (`{rep['target_biz_id']}`) | **SHA-256**：`{rep['sha256'][:16]}…`",
        "",
    ]
    if rep["blockers"]:
        lines.append("## 阻断项（必须修复）")
        lines.append("")
        for b in rep["blockers"]:
            lines.append(f"- [BLOCK] {b}")
        lines.append("")
    if rep["warnings"]:
        lines.append("## 提示项")
        lines.append("")
        for w in rep["warnings"]:
            lines.append(f"- [WARN] {w}")
        lines.append("")

    lines.append("## 4 步发布与运行时切换命令（默认 `--dry-run`）")
    lines.append("")
    lines.append("```bash")
    lines.extend(rep["commands"])
    lines.append("```")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 7: Douyin Official AI Avatar & Self-Hosted Agent (high-code-avatar) Studio."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("status", help="Inspect AI Avatar persona, 3 scenarios, voice status & self-hosted deployment")
    p_st.add_argument("--json", action="store_true", help="Output raw JSON")
    p_st.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")

    p_dp = sub.add_parser("draft-persona", help="Draft a compliant AI Avatar persona from your top-performing works")
    p_dp.add_argument("--count", type=int, default=15, help="Number of own works to analyze (default: 15)")
    p_dp.add_argument("--tone", default="", help="Optional desired persona speaking tone")
    p_dp.add_argument("--shell", choices=["posix", "powershell"], default="posix", help="Shell syntax for generated commands")
    p_dp.add_argument("--json", action="store_true", help="Output raw JSON")
    p_dp.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")

    p_ac = sub.add_parser("agent-check", help="Validate a high-code-avatar ZIP for size, integrity & secret leaks")
    p_ac.add_argument("--zip", default="", help="Local ZIP package path")
    p_ac.add_argument("--biz-id", choices=["comment", "format", "im_doppe_single_chat"], default="format", help="Target scenario to bind after deployment")
    p_ac.add_argument("--shell", choices=["posix", "powershell"], default="posix", help="Shell syntax for generated commands")
    p_ac.add_argument("--json", action="store_true", help="Output raw JSON")
    p_ac.add_argument("--demo", action="store_true", help="Run with offline synthetic demo check")

    args = parser.parse_args()
    try:
        if args.command == "status":
            rep = run_status(args)
            print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_status_markdown(rep))
        elif args.command == "draft-persona":
            rep = run_draft_persona(args)
            print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_draft_persona_markdown(rep))
        else:
            rep = run_agent_check(args)
            print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_agent_check_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
