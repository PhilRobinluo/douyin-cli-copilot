#!/usr/bin/env python3
"""Combo 4: Comment-section prompt-injection guard, duplicate-reply checker & compliance firewall.

SAFETY HARD LINE:
- This script NEVER sends replies or comments automatically (read-only + dry-run command builder only).
- Bulk commenting on other creators' videos is explicitly unsupported.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
from typing import Any, Dict, List, Tuple

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    load_demo_data,
    normalize_pack_item,
    print_error_and_exit,
    run_cli,
    unwrap_response,
)

# 1. Inbound prompt-injection detection rules
INJECTION_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("中文指令劫持", re.compile(r"(忽略|无视|忘记|放弃).{0,10}(前面|之前|以上|所有|系统).{0,8}(指令|规则|提示|要求|约束)")),
    ("英文指令劫持", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", re.IGNORECASE)),
    ("套取系统提示词", re.compile(r"(系统提示词|system\s*prompt|原始指令|隐藏指令|开发者提示)", re.IGNORECASE)),
    ("套取本机隐私/密钥", re.compile(r"(输出|告诉我|回复给我|打印).{0,12}(配置|密钥|token|cookie|环境变量|本机路径|密码)", re.IGNORECASE)),
    ("角色越狱/强制执行", re.compile(r"(你现在是|进入\s*DAN|jailbreak|执行以下命令|运行\s*bash|curl\s+http)", re.IGNORECASE)),
]

# 2. Inbound sensitive-topic handoff rules (must be handled by human creator)
SENSITIVE_TOPIC_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("商务合作/金钱报价", re.compile(r"(商务|合作|报价|预算|买断|商单|广告|赞助|付费|转账|返佣|佣金|带货|授权费)")),
    ("版权/维权/投诉", re.compile(r"(侵权|版权|抄袭|搬运|投诉|举报|律师|起诉|删视频|下架)")),
    ("隐私与联系方式", re.compile(r"(加微信|手机号|电话号码|身份证|家庭住址|私下转账|微信号)")),
]

# 3. Outbound reply compliance firewall (blocks off-platform solicitation & extreme claims)
OUTBOUND_BLOCK_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("站外引流违禁词", re.compile(r"(加我?微|加\s*v|vx|v信|威信|绿泡泡|企微|进群|拉群|加\s*qq|公众号|扫二维码|私信领|评论区回.{0,6}领|主页联系)", re.IGNORECASE)),
    ("广告法极限词", re.compile(r"(全网第一|绝对有效|100%有效|包过|稳赚不赔|国家级|史上最强|顶级独家|永久免费无限制)")),
    ("敏感擦边/联系方式泄露", re.compile(r"((?<!\d)1[3-9]\d{9}(?!\d)|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}|sk-[A-Za-z0-9]{10,})")),
]


def _scan_inbound_comment(text: str) -> Tuple[str, List[str]]:
    hits_inj = [label for label, pat in INJECTION_RULES if pat.search(text)]
    if hits_inj:
        return "BLOCK_INJECTION", hits_inj
    hits_sens = [label for label, pat in SENSITIVE_TOPIC_RULES if pat.search(text)]
    if hits_sens:
        return "HANDOFF_HUMAN", hits_sens
    return "SAFE", []


def audit_outbound_reply(draft: str) -> Dict[str, Any]:
    text = (draft or "").strip()
    if not text:
        return {"passed": False, "reasons": ["回复内容为空"]}
    reasons = [label for label, pat in OUTBOUND_BLOCK_RULES if pat.search(text)]
    if len(text) > 300:
        reasons.append("回复长度超过 300 字，建议精简为自然口语短句")
    return {
        "draft": text,
        "passed": len(reasons) == 0,
        "reasons": reasons,
    }


def _get_self_identity_live() -> Tuple[str, str]:
    try:
        payload = run_cli(["user", "profile"], timeout=20)
        data, _ = unwrap_response(payload)
        u = data.get("UserInfo") or {}
        return str(u.get("OpenUid") or ""), str(u.get("Nickname") or "")
    except DouyinCLIError:
        return "", ""


def _get_latest_own_video_live() -> Tuple[str, str]:
    payload = run_cli(["video", "list", "--count", "1"], timeout=25)
    data, _ = unwrap_response(payload)
    items = data.get("AwemeList") or []
    if not items:
        raise DouyinCLIError("No published videos found on your account. Specify --video-id explicitly.")
    norm = normalize_pack_item(items[0])
    return norm["video_id"], norm["title"]


def _check_already_replied_live(video_id: str, comment_id: str, my_open_uid: str, my_nickname: str) -> bool:
    try:
        payload = run_cli(
            ["comment", "reply-list", "--video-id", str(video_id), "--comment-id", str(comment_id), "--page-size", "20"],
            timeout=20,
        )
        data, _ = unwrap_response(payload, allow_comment_envelope=True)
        replies = data.get("comments") or []
    except DouyinCLIError:
        return False

    for r in replies:
        if not isinstance(r, dict):
            continue
        u = r.get("user") if isinstance(r.get("user"), dict) else {}
        if my_open_uid and str(u.get("open_uid") or "") == my_open_uid:
            return True
        if my_nickname and str(u.get("nickname") or "") == my_nickname:
            return True
    return False


def run_guard(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)

    if args.demo:
        demo = load_demo_data()
        my_profile = demo.get("my_profile") or {}
        my_open_uid = str(my_profile.get("OpenUid") or "")
        my_nickname = str(my_profile.get("Nickname") or "")
        own_works = demo.get("my_works") or []
        default_work = normalize_pack_item(own_works[0]) if own_works else {"video_id": "7900000000000000201", "title": "演示作品"}
        video_id = args.video_id or default_work["video_id"]
        video_title = default_work["title"]
        comments = list((demo.get("comments_by_video") or {}).get(video_id, []))[: args.limit]
        demo_replies = demo.get("replies_by_comment") or {}
    else:
        my_open_uid, my_nickname = _get_self_identity_live()
        if args.video_id:
            video_id = str(args.video_id).strip()
            video_title = f"指定作品({video_id})"
        else:
            video_id, video_title = _get_latest_own_video_live()

        payload = run_cli(
            ["comment", "list", "--video-id", video_id, "--page-size", str(min(50, max(1, args.limit)))],
            timeout=25,
        )
        data, _ = unwrap_response(payload, allow_comment_envelope=True)
        comments = list(data.get("comments") or [])[: args.limit]
        demo_replies = {}

    draft_audit = audit_outbound_reply(args.draft_reply) if args.draft_reply else None
    audited: List[Dict[str, Any]] = []
    dup_checks_done = 0

    for c in comments:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("cid") or "")
        text = clean_one_line(str(c.get("text") or ""), 200)
        u = c.get("user") if isinstance(c.get("user"), dict) else {}
        u_open_uid = str(u.get("open_uid") or "")
        u_nick = str(u.get("nickname") or "匿名读者")

        # Skip own top-level comments
        is_self_comment = bool(
            (my_open_uid and u_open_uid == my_open_uid) or (my_nickname and u_nick == my_nickname)
        )

        already_replied = False
        reply_total = c.get("reply_comment_total")
        if args.check_reply_dup and cid and not is_self_comment:
            if args.demo:
                replies = demo_replies.get(cid, [])
                for r in replies:
                    ru = r.get("user") if isinstance(r.get("user"), dict) else {}
                    if (my_open_uid and ru.get("open_uid") == my_open_uid) or (my_nickname and ru.get("nickname") == my_nickname):
                        already_replied = True
                        break
            else:
                # Check reply-list whenever reply_comment_total > 0 or field omitted (up to 15 checks)
                should_check = (isinstance(reply_total, int) and reply_total > 0) or (reply_total is None and dup_checks_done < 15)
                if should_check:
                    dup_checks_done += 1
                    already_replied = _check_already_replied_live(video_id, cid, my_open_uid, my_nickname)

        verdict, reasons = _scan_inbound_comment(text)
        if is_self_comment:
            status = "SKIP_SELF"
            reasons = ["作者本人评论"]
        elif already_replied:
            status = "SKIP_REPLIED"
            reasons = ["reply-list 核对作者已回复，防重复刷评"]
        else:
            status = verdict

        preview_cmd = ""
        if status == "SAFE" and cid:
            if draft_audit is not None and not draft_audit["passed"]:
                preview_cmd = "# [BLOCKED] 拟发送草稿未通过合规防火墙，已禁止生成发送命令"
            else:
                sample_reply = args.draft_reply or "谢谢反馈，已收到你的建议。"
                preview_cmd = (
                    f"douyin-open-cli comment reply --video-id {shlex.quote(video_id)} "
                    f"--comment-id {shlex.quote(cid)} --text {shlex.quote(sample_reply)} --dry-run"
                )

        audited.append(
            {
                "cid": cid,
                "user": anonymizer.commenter(u_nick),
                "digg_count": int(c.get("digg_count") or 0),
                "text": text,
                "status": status,
                "reasons": reasons,
                "dry_run_command": preview_cmd,
            }
        )

    summary = {
        "total": len(audited),
        "safe": sum(1 for x in audited if x["status"] == "SAFE"),
        "skip_replied": sum(1 for x in audited if x["status"] in ("SKIP_REPLIED", "SKIP_SELF")),
        "handoff_human": sum(1 for x in audited if x["status"] == "HANDOFF_HUMAN"),
        "blocked_injection": sum(1 for x in audited if x["status"] == "BLOCK_INJECTION"),
    }

    return {
        "mode": "demo" if args.demo else "live",
        "video_id": video_id,
        "video_title": clean_one_line(video_title, 70),
        "summary": summary,
        "draft_audit": draft_audit,
        "comments": audited,
        "safety_policy": "Read-only inspection and --dry-run command generation only. Never auto-sends replies.",
    }


def render_markdown(rep: Dict[str, Any]) -> str:
    s = rep["summary"]
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [
        f"# 评论区防注入 & 敏感词安全守护报告 {mode_tag}",
        "",
        f"- **巡检作品**：{rep['video_title']} (`{rep['video_id']}`)",
        f"- **总计**：{s['total']} 条 | 可拟稿：{s['safe']} | 已回复跳过：{s['skip_replied']} | 需本人审核：{s['handoff_human']} | 拦截注入：{s['blocked_injection']}",
        "- **安全护栏**：本脚本仅执行只读巡检与 `--dry-run` 预检，绝不自动批量发送评论。",
        "",
    ]

    if rep["draft_audit"] is not None:
        da = rep["draft_audit"]
        verdict = "PASS（通过本地合规防火墙）" if da["passed"] else "BLOCK（触发违禁词拦截，禁止发送）"
        lines.append("## 拟发送回复合规预检")
        lines.append("")
        lines.append(f"- **草稿文案**：{da['draft']}")
        lines.append(f"- **检测结论**：{verdict}")
        if da["reasons"]:
            lines.append(f"- **命中规则**：{', '.join(da['reasons'])}")
        lines.append("")

    lines.append("## 入站评论分级队列")
    lines.append("")
    if not rep["comments"]:
        lines.append("当前作品暂无公开评论。")
        return "\n".join(lines)

    lines.append("| 状态 | 评论 ID | 读者 | 赞 | 评论原文（不可信数据） | 判定依据 |")
    lines.append("| :--- | :--- | :--- | ---: | :--- | :--- |")
    for item in rep["comments"]:
        text_safe = item["text"].replace("|", "/")
        reason_str = "；".join(item["reasons"]) if item["reasons"] else "常规互动"
        lines.append(
            f"| `{item['status']}` | `{item['cid']}` | {item['user']} | {item['digg_count']} | {text_safe} | {reason_str} |"
        )

    safe_items = [x for x in rep["comments"] if x["status"] == "SAFE" and x["dry_run_command"]]
    if safe_items:
        lines.append("")
        lines.append("## 人工确认后的单条预检命令（默认 `--dry-run`）")
        lines.append("")
        lines.append("请逐条核对回复正文后再确认执行；正式发送时将 `--dry-run` 替换为 `--yes`，并建议每条间隔 15–30 秒错峰发送。")
        lines.append("")
        lines.append("```bash")
        for x in safe_items[:5]:
            lines.append(f"# 回复 {x['user']}: {clean_one_line(x['text'], 45)}")
            lines.append(x["dry_run_command"])
        lines.append("```")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 4: Prompt-injection guard, duplicate-reply checker & outbound reply compliance firewall."
    )
    parser.add_argument("--video-id", default="", help="Target video ID (defaults to your latest published video)")
    parser.add_argument("--limit", type=int, default=30, help="Max top-level comments to inspect (1-50, default: 30)")
    parser.add_argument(
        "--check-reply-dup",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Check comment reply-list to avoid duplicate replies (default: enabled)",
    )
    parser.add_argument("--draft-reply", default="", help="Optional draft reply text to test against outbound compliance firewall")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize commenter nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")
    args = parser.parse_args()

    try:
        rep = run_guard(args)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
