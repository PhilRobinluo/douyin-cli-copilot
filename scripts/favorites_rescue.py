#!/usr/bin/env python3
"""Combo 3: Zero-download Douyin favorites rescue with parallel text extraction & keyword filter (stdlib only)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    fetch_video_text,
    format_num,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    parallel_map,
    print_error_and_exit,
    run_cli,
    unwrap_response,
    wrap_untrusted_data,
)

TOPIC_RULES = [
    ("AI 与效率工作流", ("AI", "工作流", "提示词", "自动化", "CLI", "Agent", "大模型", "效率工具", "命令行", "Skill", "脚本")),
    ("编程与独立开发", ("Python", "代码", "编程", "开发", "开源", "GitHub", "前端", "后端", "数据库", "架构", "Linux")),
    ("内容创作与运营", ("短视频", "剪辑", "文案", "选题", "复盘", "流量", "爆款", "涨粉", "口播", "封面", "图文")),
    ("知识管理与学习", ("知识管理", "收藏夹", "笔记", "阅读", "学习", "Obsidian", "Notion", "方法论", "思维")),
    ("生活与兴趣技能", ("咖啡", "美食", "食谱", "旅行", "健身", "摄影", "桌面", "数码", "居家", "理财")),
]


def _classify_topic(text: str) -> str:
    combined = text or ""
    best_topic = ""
    best_hits = 0
    for topic, keywords in TOPIC_RULES:
        hits = sum(1 for kw in keywords if kw.lower() in combined.lower())
        if hits > best_hits:
            best_hits = hits
            best_topic = topic
    if best_topic:
        return best_topic

    tags = re.findall(r"#([\u4e00-\u9fffA-Za-z0-9_\-]{2,14})", combined)
    if tags:
        return f"标签 · #{tags[0]}"
    return "综合收藏"


def _fetch_favorites_live(limit: int) -> List[Dict[str, Any]]:
    """Fetch favorites using microsecond Cursor pagination (NOT milliseconds!)."""
    items: List[Dict[str, Any]] = []
    seen = set()
    max_time = 0
    max_pages = max(2, (limit // 15) + 4)

    for _ in range(max_pages):
        if len(items) >= limit:
            break
        batch = min(30, max(1, limit - len(items)))
        args = ["user", "favorites", "--count", str(batch)]
        if max_time > 0:
            args.extend(["--max-time", str(max_time)])

        payload = run_cli(args)
        data, _ = unwrap_response(payload)
        raw_items = data.get("Items") or data.get("AwemeList") or []
        if not isinstance(raw_items, list) or not raw_items:
            break

        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            norm = normalize_pack_item(entry)
            vid = norm["video_id"]
            if vid and vid in seen:
                continue
            if vid:
                seen.add(vid)
            items.append(norm)
            if len(items) >= limit:
                break

        has_more = bool(data.get("HasMore"))
        next_cursor = int(data.get("Cursor") or 0)
        # Note: user favorites Cursor is in Unix microseconds (16 digits); pass verbatim.
        if not has_more or next_cursor <= 0 or (max_time > 0 and next_cursor >= max_time):
            break
        max_time = next_cursor

    return items[:limit]


def run_rescue(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)
    use_cache = not getattr(args, "no_cache", False)
    keyword_filter = (getattr(args, "keyword", "") or "").strip().lower()

    if args.demo:
        demo = load_demo_data()
        items = [normalize_pack_item(x) for x in (demo.get("favorites") or [])][: args.limit]
        demo_texts = demo.get("video_texts") or {}
    else:
        items = _fetch_favorites_live(args.limit)
        demo_texts = {}

    if keyword_filter:
        items = [
            it
            for it in items
            if keyword_filter in f"{it['title']} {it['desc']} {it['author_name']}".lower()
        ]

    text_quota = max(0, min(args.with_text, len(items)))
    text_by_vid: Dict[str, str] = {}

    if text_quota > 0:
        target_vids = [it["video_id"] for it in items[:text_quota] if it["video_id"]]
        if args.demo:
            for vid in target_vids:
                text_by_vid[vid] = str(demo_texts.get(vid) or "").strip()
        else:
            def _safe_text(vid: str) -> str:
                try:
                    return fetch_video_text(vid, use_cache=use_cache)
                except DouyinCLIError:
                    return ""

            extracted_list = parallel_map(_safe_text, target_vids, max_workers=4)
            for vid, txt in zip(target_vids, extracted_list):
                text_by_vid[vid] = txt

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    text_extracted = 0

    for item in items:
        vid = item["video_id"]
        summary_text = text_by_vid.get(vid, "")
        text_source = "video_text" if summary_text else "desc"
        if summary_text:
            text_extracted += 1
        else:
            summary_text = clean_one_line(item["desc"], 160)

        topic = _classify_topic(f"{item['title']} {item['desc']} {summary_text[:120]}")
        record = {
            "video_id": vid,
            "title": clean_one_line(item["title"], 64),
            "author": anonymizer.author(item["author_name"]),
            "published_at": format_ts(item["create_time"], "%Y-%m-%d"),
            "digg_count": item["digg_count"],
            "collect_count": item["collect_count"],
            "url": item["share_url"],
            "topic": topic,
            "summary_source": text_source,
            "summary": clean_one_line(summary_text, 180),
        }
        grouped.setdefault(topic, []).append(record)

    ordered_groups = [
        {"topic": topic, "count": len(rows), "items": rows}
        for topic, rows in sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    return {
        "mode": "demo" if args.demo else "live",
        "keyword_filter": getattr(args, "keyword", "") or "",
        "total_favorites": len(items),
        "text_requested": text_quota,
        "text_extracted": text_extracted,
        "groups": ordered_groups,
    }


def render_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    kf = f" | 筛选词：`{rep['keyword_filter']}`" if rep.get("keyword_filter") else ""
    lines = [
        f"# 吃灰收藏夹免下载救援清单 {mode_tag}",
        "",
        f"- 整理条数：{rep['total_favorites']} 条{kf} | 并发提取口播文本：{rep['text_extracted']}/{rep['text_requested']} 条 | 零视频下载、零本地占盘",
        "",
    ]

    if not rep["groups"]:
        lines.append("当前未读取到符合条件的收藏条目（若账号有收藏，请核查 `python3 scripts/doctor.py` 的 `user.video.engagement.records` 权限）。")
        return "\n".join(lines)

    lines.append("## 主题索引")
    lines.append("")
    lines.append("| 主题分类 | 条数 |")
    lines.append("| :--- | ---: |")
    for g in rep["groups"]:
        lines.append(f"| {g['topic']} | {g['count']} |")

    body_lines: List[str] = []
    for g in rep["groups"]:
        body_lines.append(f"## {g['topic']}（{g['count']} 条）")
        body_lines.append("")
        for item in g["items"]:
            src_badge = "已提口播文本" if item["summary_source"] == "video_text" else "文案摘要"
            body_lines.append(
                f"- **[{item['title']}]({item['url']})** — {item['author']} | 发布 {item['published_at']} | "
                f"赞 {format_num(item['digg_count'])} / 藏 {format_num(item['collect_count'])} | `{src_badge}`"
            )
            body_lines.append(f"  - 要点：{item['summary']}")
        body_lines.append("")

    lines.append("")
    fenced, _ = wrap_untrusted_data("\n".join(body_lines).strip(), label="untrusted_douyin_favorites")
    lines.append(fenced)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 3: Rescue Douyin favorites into a searchable Markdown knowledge list without downloading videos."
    )
    parser.add_argument("--limit", type=int, default=30, help="Max favorite videos to scan (default: 30)")
    parser.add_argument("--with-text", type=int, default=10, help="Extract video text for top N items in parallel (default: 10)")
    parser.add_argument("--keyword", default="", help="Optional case-insensitive keyword filter across title/desc/author")
    parser.add_argument("--out", default="", help="Optional path to save Markdown/JSON output")
    parser.add_argument("--no-cache", action="store_true", help="Bypass 15-minute local TTL cache")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")
    args = parser.parse_args()

    try:
        rep = run_rescue(args)
        rendered = json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_markdown(rep)
        if args.out:
            out_path = Path(args.out).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
