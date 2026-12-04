#!/usr/bin/env python3
"""Combo 2: Full-dimension viral video autopsy with parallel fetch & brief export (stdlib only)."""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    extract_video_id,
    fetch_video_text_detail,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    lookup_author_followers,
    normalize_pack_item,
    print_error_and_exit,
    run_cli,
    safe_ratio,
    scrub_mentions,
    strip_transcript_urls,
    unwrap_response,
    wrap_untrusted_data,
)

QUESTION_RE = re.compile(r"([?？]|怎么|如何|请问|能不能|为什么|求|有没有|怎么办|哪里|区别|教程)")


def _fetch_comments_paginated(video_id: str, limit: int) -> List[Dict[str, Any]]:
    all_comments: List[Dict[str, Any]] = []
    seen = set()
    cursor = "0"
    remaining = max(0, limit)
    max_pages = max(1, (limit // 50) + 2)

    for _ in range(max_pages):
        if remaining <= 0:
            break
        page_size = min(50, remaining)
        payload = run_cli(
            [
                "comment",
                "list",
                "--video-id",
                str(video_id),
                "--page-size",
                str(page_size),
                "--page-token",
                str(cursor),
            ],
            timeout=25,
        )
        data, _ = unwrap_response(payload, allow_comment_envelope=True)
        items = data.get("comments") or []
        if not isinstance(items, list) or not items:
            break

        for c in items:
            cid = str(c.get("cid") or "")
            if cid and cid in seen:
                continue
            if cid:
                seen.add(cid)
            all_comments.append(c)
            remaining -= 1
            if remaining <= 0:
                break

        has_more = bool(data.get("has_more"))
        next_cursor = str(data.get("cursor") or "")
        if not has_more or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    return all_comments[:limit]


def _diagnose_viral_mechanism(digg: int, collect: int, comment: int, share: int, like_fan: Optional[float]) -> List[str]:
    notes: List[str] = []
    clr = safe_ratio(collect, digg)
    cmr = safe_ratio(comment, digg)
    shr = safe_ratio(share, digg)

    if like_fan is not None:
        if like_fan >= 1.0:
            notes.append(f"强破圈黑马（赞粉比 {like_fan:.2f}x）：内容本身自带跨圈层穿透力，而非依赖老粉底盘。")
        elif like_fan >= 0.3:
            notes.append(f"健康自然流量（赞粉比 {like_fan:.2f}x）：内容精准击中目标受众，值得拆解开场钩子。")
        else:
            notes.append(f"偏粉丝盘驱动（赞粉比 {like_fan:.2f}x）：复刻时需剥离大号背书效应，聚焦可迁移结构。")

    if clr >= 0.35:
        notes.append(f"高实用/资料型内容（藏赞比 {format_pct(clr)}）：观众认为值得反复回看或照抄步骤。")
    if cmr >= 0.08:
        notes.append(f"强讨论/争议驱动（评赞比 {format_pct(cmr)}）：观点或痛点触发大量站队、补充或追问。")
    if shr >= 0.15:
        notes.append(f"强社交货币/转发裂变（转赞比 {format_pct(shr)}）：具备“转发给同事/朋友看”的社交背书价值。")
    if not notes:
        notes.append("常规情绪/娱乐互动结构：以顺手点赞为主，收藏与讨论密度偏低。")
    return notes


def _render_remake_brief(rep: Dict[str, Any]) -> str:
    m = rep["metrics"]
    lines = [
        f"# 爆款二创结构简报：{clean_one_line(rep['title'], 70)}",
        "",
        f"- **原作品 ID**：`{rep['video_id']}` | **赞/藏/评/转**：{format_num(m['digg_count'])} / {format_num(m['collect_count'])} / {format_num(m['comment_count'])} / {format_num(m['share_count'])}",
        f"- **原链**：{rep['url']}",
        "",
        "## 一、为什么能爆（机制拆解）",
        "",
    ]
    for d in rep["diagnosis"]:
        lines.append(f"- {d}")
    lines.extend(["", "## 二、观众未满足的高频追问（直接做差异化切口）", ""])
    if rep["audience_questions"]:
        for q in rep["audience_questions"][:6]:
            lines.append(f"- [赞 {format_num(q['digg_count'])}] {q['text']}")
    else:
        lines.append("- 未抽到明显问句，建议聚焦把原主题讲得更具体、配真实演示案例。")
    lines.extend(
        [
            "",
            "## 三、反抄袭二创落地框架",
            "",
            "1. **开场 3 秒**：用最高赞评论痛点或反直觉对比切入，绝不照抄原台词；",
            "2. **核心演示**：换用你自己的真实案例/一手屏幕实录把原理一步步演透；",
            "3. **结尾定格**：给出一句大实话判断或可立刻验证的小清单，不放任何评论区私域引流。",
        ]
    )
    return "\n".join(lines)


def run_autopsy(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)
    use_cache = not getattr(args, "no_cache", False)

    if args.demo:
        demo = load_demo_data()
        vid = extract_video_id(args.input, allow_network=False) if args.input else "7900000000000000101"
        raw_pack = (demo.get("video_packs") or {}).get(vid)
        if not raw_pack:
            vid = next(iter((demo.get("video_packs") or {}).keys()))
            raw_pack = demo["video_packs"][vid]
        video = normalize_pack_item(raw_pack)
        vtext = str((demo.get("video_texts") or {}).get(vid, "")).strip()
        transcript_status = "ok" if vtext else "missing"
        transcript_reason = "" if vtext else "Demo 样本无文稿"
        transcript_clean_chars = len(strip_transcript_urls(vtext))
        comments = list((demo.get("comments_by_video") or {}).get(vid, []))[: args.comments]
        user_rec = (demo.get("users_lookup") or {}).get(video["author_name"])
        followers = int(user_rec["follower_count"]) if isinstance(user_rec, dict) and "follower_count" in user_rec else None
    else:
        if not args.input:
            raise DouyinCLIError("Missing --input. Provide a Douyin URL, share text, or numeric video ID (or pass --demo).")
        vid = extract_video_id(args.input, allow_network=True)
        payload = run_cli(["video", "get", "--video-id", vid], retry_readonly=True)
        data, _ = unwrap_response(payload)
        video_info = data.get("VideoInfo") or {}
        raw_pack = video_info.get(vid) or (next(iter(video_info.values())) if video_info else None)
        if not isinstance(raw_pack, dict):
            not_exist = data.get("NotExistVideos") or []
            raise DouyinCLIError(f"Video {vid} not found or inaccessible (NotExistVideos={not_exist}).")
        video = normalize_pack_item(raw_pack)

        # Parallelize the 3 independent read-only lookups (cuts ~22s -> ~6-8s)
        def _safe_text() -> Dict[str, Any]:
            try:
                return fetch_video_text_detail(vid, use_cache=use_cache)
            except DouyinCLIError as exc:
                return {"text": "", "status": "missing", "clean_char_count": 0, "reason": str(exc)}

        def _safe_comments() -> List[Dict[str, Any]]:
            if args.comments <= 0:
                return []
            try:
                return _fetch_comments_paginated(vid, args.comments)
            except DouyinCLIError:
                return []

        with ThreadPoolExecutor(max_workers=3) as pool:
            f_text = pool.submit(_safe_text)
            f_cmts = pool.submit(_safe_comments)
            f_fans = pool.submit(lookup_author_followers, video["author_name"], use_cache)
            tdet = f_text.result()
            vtext = str(tdet.get("text") or "")
            transcript_status = str(tdet.get("status") or ("ok" if vtext else "missing"))
            transcript_reason = str(tdet.get("reason") or "")
            transcript_clean_chars = int(tdet.get("clean_char_count") or len(strip_transcript_urls(vtext)))
            comments = f_cmts.result()
            followers = f_fans.result()

    digg = video["digg_count"]
    collect = video["collect_count"]
    comment_cnt = video["comment_count"]
    share = video["share_count"]
    like_fan = safe_ratio(digg, followers) if followers and followers > 0 else None

    sorted_comments = sorted(comments, key=lambda c: -int(c.get("digg_count") or 0))
    top_comments = []
    questions = []
    for c in sorted_comments:
        text = clean_one_line(str(c.get("text") or ""), 150)
        if not text:
            continue
        if anonymizer.enabled:
            text = scrub_mentions(text)
        user = c.get("user") if isinstance(c.get("user"), dict) else {}
        entry = {
            "cid": str(c.get("cid") or ""),
            "user": anonymizer.commenter(str(user.get("nickname") or "匿名读者")),
            "digg_count": int(c.get("digg_count") or 0),
            "text": text,
        }
        if len(top_comments) < 8:
            top_comments.append(entry)
        if QUESTION_RE.search(text) and len(questions) < 8:
            questions.append(entry)

    rep: Dict[str, Any] = {
        "mode": "demo" if args.demo else "live",
        "video_id": vid,
        "url": video["share_url"],
        "title": video["title"],
        "desc": video["desc"],
        "author": anonymizer.author(video["author_name"]),
        "author_followers": followers,
        "published_at": format_ts(video["create_time"]),
        "metrics": {
            "digg_count": digg,
            "collect_count": collect,
            "comment_count": comment_cnt,
            "share_count": share,
            "like_fan_ratio": round(like_fan, 2) if like_fan is not None else None,
            "collect_like_ratio": round(safe_ratio(collect, digg), 3),
            "comment_like_ratio": round(safe_ratio(comment_cnt, digg), 3),
            "share_like_ratio": round(safe_ratio(share, digg), 3),
        },
        "diagnosis": _diagnose_viral_mechanism(digg, collect, comment_cnt, share, like_fan),
        "transcript_status": transcript_status,
        "transcript_reason": transcript_reason,
        "transcript_clean_chars": transcript_clean_chars,
        "high_quality_text": vtext,
        "comments_sampled": len(comments),
        "top_comments": top_comments,
        "audience_questions": questions,
    }

    if getattr(args, "export_brief", ""):
        bp = Path(args.export_brief).expanduser()
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(_render_remake_brief(rep) + "\n", encoding="utf-8")
        rep["brief_exported"] = str(bp)

    return rep


def render_markdown(rep: Dict[str, Any]) -> str:
    m = rep["metrics"]
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lfr_str = f"{m['like_fan_ratio']:.2f}x" if m["like_fan_ratio"] is not None else "-"
    lines = [
        f"# 爆款全维解剖报告 {mode_tag}",
        "",
        f"- **作品标题**：{clean_one_line(rep['title'], 90)}",
        f"- **作品 ID**：`{rep['video_id']}` | **发布时间**：{rep['published_at']} | **原链**：{rep['url']}",
        f"- **作者**：{rep['author']}（粉丝：{format_num(rep['author_followers']) if rep['author_followers'] is not None else '未查到'}）",
    ]
    if rep.get("brief_exported"):
        lines.append(f"- **已导出二创简报**：`{rep['brief_exported']}`")
    lines.extend(
        [
            "",
            "## 一、四维互动与传播比值",
            "",
            "| 点赞 | 收藏 | 评论 | 转发 | 赞粉比 | 藏赞比 | 评赞比 | 转赞比 |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            f"| {format_num(m['digg_count'])} | {format_num(m['collect_count'])} | {format_num(m['comment_count'])} | "
            f"{format_num(m['share_count'])} | {lfr_str} | "
            f"{format_pct(m['collect_like_ratio'])} | {format_pct(m['comment_like_ratio'])} | {format_pct(m['share_like_ratio'])} |",
            "",
            "## 二、爆款机制诊断",
            "",
        ]
    )
    for d in rep["diagnosis"]:
        lines.append(f"- {d}")

    lines.extend(["", "## 三、正文与口播/画面文本提取（video text）", ""])
    content_block = [f"**原始文案**：{clean_one_line(rep['desc'], 240)}", ""]
    if rep["high_quality_text"]:
        content_block.append("**服务端提取内容文本**：")
        content_block.append("")
        content_block.append(rep["high_quality_text"])
    else:
        content_block.append(
            "**服务端提取内容文本**：（空）—— 常见原因：视频刚发布不足 6 小时、纯画面无口播，或服务端尚未索引 `high_quality_text`。"
        )
    fenced_text, _ = wrap_untrusted_data("\n".join(content_block), label="untrusted_douyin_transcript")
    lines.append(fenced_text)

    lines.extend(["", f"## 四、高赞评论与观众未满足需求（抽样 {rep['comments_sampled']} 条）", ""])
    cmt_lines: List[str] = []
    if rep["audience_questions"]:
        cmt_lines.append("### 观众高频追问（可直接转化为下一条续集/拆解选题）")
        for q in rep["audience_questions"]:
            cmt_lines.append(f"- [赞 {format_num(q['digg_count'])}] {q['user']}：{q['text']}")
        cmt_lines.append("")

    if rep["top_comments"]:
        cmt_lines.append("### 高赞 Top 评论")
        for c in rep["top_comments"]:
            cmt_lines.append(f"- [赞 {format_num(c['digg_count'])}] {c['user']}：{c['text']}")
    else:
        cmt_lines.append("- 暂无可读取评论。")

    fenced_cmts, _ = wrap_untrusted_data("\n".join(cmt_lines).strip(), label="untrusted_douyin_comments")
    lines.append(fenced_cmts)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 2: Full-dimension viral video autopsy from Douyin URL / share text / ID."
    )
    parser.add_argument("--input", default="", help="Douyin video URL, share text, or numeric video ID")
    parser.add_argument("--comments", type=int, default=50, help="Max comments to inspect (default: 50)")
    parser.add_argument("--export-brief", default="", help="Optional path to export a structured Markdown remake brief")
    parser.add_argument("--no-cache", action="store_true", help="Bypass 15-minute local TTL cache")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator and commenter nicknames + @mentions")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")
    args = parser.parse_args()

    try:
        rep = run_autopsy(args)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
