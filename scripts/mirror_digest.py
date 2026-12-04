#!/usr/bin/env python3
"""Combo 5: Personal scrolling behavior mirror + 'Today on Douyin' text digest (stdlib only)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from typing import Any, Dict, List, Set, Tuple

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    extract_hashtags_and_terms,
    fetch_video_text,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    normalize_search_item,
    normalize_ts_to_sec,
    print_error_and_exit,
    run_cli,
    safe_ratio,
    unwrap_response,
)


def _fetch_history_live(limit: int) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Fetch watch history with millisecond Cursor pagination."""
    items: List[Dict[str, Any]] = []
    date_map: Dict[str, int] = {}
    seen: Set[str] = set()
    max_time = 0
    max_pages = max(2, (limit // 20) + 4)

    for _ in range(max_pages):
        if len(items) >= limit:
            break
        batch = min(30, max(1, limit - len(items)))
        args = ["history", "video", "--count", str(batch)]
        if max_time > 0:
            args.extend(["--max-time", str(max_time)])
        payload = run_cli(args)
        data, _ = unwrap_response(payload)

        raw_map = data.get("ItemDateMap") or {}
        if isinstance(raw_map, dict):
            for k, v in raw_map.items():
                date_map[str(k)] = normalize_ts_to_sec(v)

        raw_list = data.get("AwemeList") or []
        if not isinstance(raw_list, list) or not raw_list:
            break

        for entry in raw_list:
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
        if not has_more or next_cursor <= 0 or (max_time > 0 and next_cursor >= max_time):
            break
        max_time = next_cursor

    return items[:limit], date_map


def _fetch_likes_live(limit: int = 30) -> List[Dict[str, Any]]:
    try:
        payload = run_cli(["user", "likes", "--count", str(min(30, max(1, limit)))])
        data, _ = unwrap_response(payload)
        return [normalize_pack_item(x) for x in (data.get("AwemeList") or []) if isinstance(x, dict)]
    except DouyinCLIError:
        return []


def _fetch_favorites_live(limit: int = 30) -> List[Dict[str, Any]]:
    try:
        payload = run_cli(["user", "favorites", "--count", str(min(30, max(1, limit)))])
        data, _ = unwrap_response(payload)
        raw = data.get("Items") or data.get("AwemeList") or []
        return [normalize_pack_item(x) for x in raw if isinstance(x, dict)]
    except DouyinCLIError:
        return []


def _fetch_following_live(limit: int = 40) -> List[Dict[str, Any]]:
    """Fetch following list using Unix-second Cursor pagination."""
    users: List[Dict[str, Any]] = []
    max_time = 0
    seen: Set[str] = set()

    for _ in range(3):
        if len(users) >= limit:
            break
        batch = min(20, max(5, limit - len(users)))
        args = ["user", "following", "--count", str(batch)]
        if max_time > 0:
            args.extend(["--max-time", str(max_time)])
        try:
            payload = run_cli(args)
            data, _ = unwrap_response(payload)
        except DouyinCLIError:
            break

        raw_users = data.get("Users") or []
        create_times = data.get("CreateTimeList") or []
        if not isinstance(raw_users, list) or not raw_users:
            break

        for idx, entry in enumerate(raw_users):
            uinfo = (entry.get("UserInfo") or {}).get("BaseInfo") if isinstance(entry, dict) else {}
            if not isinstance(uinfo, dict):
                continue
            oid = str(uinfo.get("OpenId") or "")
            nick = str(uinfo.get("Nickname") or "未知账号").strip() or "未知账号"
            key = oid or nick
            if key in seen:
                continue
            seen.add(key)
            ctime = normalize_ts_to_sec(create_times[idx]) if idx < len(create_times) else 0
            users.append(
                {
                    "open_id": oid,
                    "nickname": nick,
                    "signature": clean_one_line(str(uinfo.get("Signature") or ""), 60),
                    "followed_at": format_ts(ctime, "%Y-%m-%d") if ctime else "-",
                }
            )
            if len(users) >= limit:
                break

        has_more = bool(data.get("HasMore"))
        next_cursor = int(data.get("Cursor") or 0)
        if not has_more or next_cursor <= 0 or (max_time > 0 and next_cursor >= max_time):
            break
        max_time = next_cursor

    return users[:limit]


def _bucket_hour(hour: int) -> str:
    if 6 <= hour <= 11:
        return "早晨 (06-11)"
    if 12 <= hour <= 17:
        return "午后 (12-17)"
    if 18 <= hour <= 22:
        return "晚间 (18-22)"
    return "深夜 (23-05)"


def _build_mirror(
    history: List[Dict[str, Any]],
    date_map: Dict[str, int],
    likes: List[Dict[str, Any]],
    favorites: List[Dict[str, Any]],
    following: List[Dict[str, Any]],
    anonymizer: Anonymizer,
) -> Dict[str, Any]:
    liked_ids = {x["video_id"] for x in likes if x["video_id"]}
    fav_ids = {x["video_id"] for x in favorites if x["video_id"]}

    engaged_authors: Set[str] = set()
    engaged_open_ids: Set[str] = set()
    for src in (history, likes, favorites):
        for item in src:
            if item.get("author_name"):
                engaged_authors.add(item["author_name"])
            if item.get("author_open_id"):
                engaged_open_ids.add(item["author_open_id"])

    hour_counts: Dict[int, int] = {}
    bucket_counts: Dict[str, int] = {
        "早晨 (06-11)": 0,
        "午后 (12-17)": 0,
        "晚间 (18-22)": 0,
        "深夜 (23-05)": 0,
    }
    watched_not_liked = 0
    watched_not_engaged = 0

    for item in history:
        vid = item["video_id"]
        is_liked = item.get("is_digged", False) or (vid in liked_ids)
        is_fav = item.get("is_collected", False) or (vid in fav_ids)
        if not is_liked:
            watched_not_liked += 1
        if not is_liked and not is_fav:
            watched_not_engaged += 1

        ts = date_map.get(vid, 0)
        if ts > 0:
            h = dt.datetime.fromtimestamp(ts).hour
            hour_counts[h] = hour_counts.get(h, 0) + 1
            b = _bucket_hour(h)
            bucket_counts[b] = bucket_counts.get(b, 0) + 1

    peak_hours = [
        {"hour": f"{h:02d}:00", "count": cnt}
        for h, cnt in sorted(hour_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    ]

    ghost_following = []
    for u in following:
        seen_by_oid = bool(u["open_id"] and u["open_id"] in engaged_open_ids)
        seen_by_nick = bool(u["nickname"] and u["nickname"] in engaged_authors)
        if not seen_by_oid and not seen_by_nick:
            ghost_following.append(
                {
                    "nickname": anonymizer.author(u["nickname"]),
                    "followed_at": u["followed_at"],
                    "signature": "" if anonymizer.enabled else u["signature"],
                }
            )

    top_terms = extract_hashtags_and_terms([x["desc"] for x in history + favorites])[:8]

    return {
        "history_sampled": len(history),
        "likes_sampled": len(likes),
        "favorites_sampled": len(favorites),
        "following_sampled": len(following),
        "watched_not_liked_count": watched_not_liked,
        "watched_not_liked_ratio": round(safe_ratio(watched_not_liked, len(history)), 3),
        "passive_scroll_count": watched_not_engaged,
        "passive_scroll_ratio": round(safe_ratio(watched_not_engaged, len(history)), 3),
        "time_buckets": bucket_counts,
        "peak_hours": peak_hours,
        "ghost_following_count": len(ghost_following),
        "ghost_following_sample": ghost_following[:8],
        "top_interest_terms": [{"term": t, "score": s} for t, s in top_terms],
    }


def _build_digest(
    topics: List[str],
    demo_mode: bool,
    demo_data: Dict[str, Any],
    anonymizer: Anonymizer,
) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    if not topics:
        topics = ["效率工具", "AI工作流"]

    for kw in topics:
        picked: List[Dict[str, Any]] = []
        window_used = 1
        if demo_mode:
            raw = [normalize_search_item(x) for x in (demo_data.get("search_results") or [])]
            candidates = [x for x in raw if x and (kw.lower() in x["desc"].lower() or len(topics) == 1)]
            if not candidates:
                candidates = [x for x in raw if x][:2]
            demo_texts = demo_data.get("video_texts") or {}
            for c in candidates[:2]:
                txt = str(demo_texts.get(c["video_id"]) or "").strip()
                picked.append(
                    {
                        "video_id": c["video_id"],
                        "title": clean_one_line(c["title"], 64),
                        "author": anonymizer.author(c["author_name"]),
                        "digg_count": c["digg_count"],
                        "url": c["share_url"],
                        "brief": clean_one_line(txt or c["desc"], 160),
                        "brief_source": "video_text" if txt else "desc",
                    }
                )
        else:
            raw_items: List[Dict[str, Any]] = []
            for win in (1, 7):
                try:
                    payload = run_cli(
                        ["search", "all", "--keyword", kw, "--publish-time", str(win), "--sort-type", "1", "--count", "5"],
                        timeout=25,
                    )
                    data, _ = unwrap_response(payload)
                    parsed = [normalize_search_item(x) for x in (data.get("result") or [])]
                    raw_items = [x for x in parsed if x is not None]
                    if raw_items:
                        window_used = win
                        break
                except DouyinCLIError:
                    continue

            raw_items.sort(key=lambda x: -x["digg_count"])
            for c in raw_items[:2]:
                txt = ""
                try:
                    txt = fetch_video_text(c["video_id"])
                except DouyinCLIError:
                    txt = ""
                picked.append(
                    {
                        "video_id": c["video_id"],
                        "title": clean_one_line(c["title"], 64),
                        "author": anonymizer.author(c["author_name"]),
                        "digg_count": c["digg_count"],
                        "url": c["share_url"],
                        "brief": clean_one_line(txt or c["desc"], 160),
                        "brief_source": "video_text" if txt else "desc",
                    }
                )

        sections.append({"topic": kw, "window_days": window_used, "items": picked})

    return sections


def run_mirror_digest(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)
    demo_data = load_demo_data() if args.demo else {}

    if args.demo:
        hv = demo_data.get("history_videos") or {}
        history = [normalize_pack_item(x) for x in (hv.get("AwemeList") or [])][: args.history_limit]
        date_map = {str(k): normalize_ts_to_sec(v) for k, v in (hv.get("ItemDateMap") or {}).items()}
        likes = [normalize_pack_item(x) for x in (demo_data.get("likes") or [])]
        favorites = [normalize_pack_item(x) for x in (demo_data.get("favorites") or [])]
        uf = demo_data.get("following") or {}
        raw_u = uf.get("Users") or []
        ct = uf.get("CreateTimeList") or []
        following = []
        for idx, entry in enumerate(raw_u):
            base = (entry.get("UserInfo") or {}).get("BaseInfo") or {}
            following.append(
                {
                    "open_id": str(base.get("OpenId") or ""),
                    "nickname": str(base.get("Nickname") or "未知账号"),
                    "signature": str(base.get("Signature") or ""),
                    "followed_at": format_ts(ct[idx], "%Y-%m-%d") if idx < len(ct) else "-",
                }
            )
    else:
        history, date_map = _fetch_history_live(args.history_limit)
        likes = _fetch_likes_live(30) if args.mode in ("mirror", "both") else []
        favorites = _fetch_favorites_live(30)
        following = _fetch_following_live(40) if args.mode in ("mirror", "both") else []

    mirror = (
        _build_mirror(history, date_map, likes, favorites, following, anonymizer)
        if args.mode in ("mirror", "both")
        else None
    )

    digest = None
    if args.mode in ("digest", "both"):
        if args.topics:
            topic_list = [t.strip() for t in args.topics.split(",") if t.strip()][: args.digest_topics]
        else:
            terms = extract_hashtags_and_terms([x["desc"] for x in history + favorites])
            topic_list = [t for t, _ in terms[: args.digest_topics]]
        digest = _build_digest(topic_list, args.demo, demo_data, anonymizer)

    return {
        "mode": "demo" if args.demo else "live",
        "section_mode": args.mode,
        "mirror": mirror,
        "digest": digest,
    }


def render_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [f"# 个人刷屏照妖镜 & 今日抖音速览 {mode_tag}", ""]

    m = rep.get("mirror")
    if m:
        lines.append("## 一、个人刷屏照妖镜")
        lines.append("")
        lines.append(
            f"- 抽样样本：最近观看 **{m['history_sampled']}** 条 | 喜欢 {m['likes_sampled']} 条 | "
            f"收藏 {m['favorites_sampled']} 条 | 关注 {m['following_sampled']} 人"
        )
        lines.append(
            f"- **看了不赞率**：{format_pct(m['watched_not_liked_ratio'])} ({m['watched_not_liked_count']}/{m['history_sampled']}) | "
            f"**纯划水率（不赞不藏）**：{format_pct(m['passive_scroll_ratio'])} ({m['passive_scroll_count']}/{m['history_sampled']})"
        )
        if m["peak_hours"]:
            peaks = "、".join(f"{x['hour']}({x['count']}条)" for x in m["peak_hours"])
            lines.append(f"- **刷屏高峰小时**：{peaks}")
        lines.append("")
        lines.append("### 观看时段分布")
        lines.append("")
        lines.append("| 时段 | 观看条数 |")
        lines.append("| :--- | ---: |")
        for b, cnt in m["time_buckets"].items():
            lines.append(f"| {b} | {cnt} |")

        if m["top_interest_terms"]:
            terms_str = " / ".join(f"`{x['term']}`" for x in m["top_interest_terms"])
            lines.append("")
            lines.append(f"### 你真正把时间花在了哪些主题上\n\n{terms_str}")

        lines.append("")
        lines.append(f"### 幽灵关注诊断（抽样关注中近况 0 互动：{m['ghost_following_count']} 人）")
        if m["ghost_following_sample"]:
            for g in m["ghost_following_sample"]:
                sig = f" — {g['signature']}" if g["signature"] else ""
                lines.append(f"- {g['nickname']}（关注于 {g['followed_at']}）{sig}")
        else:
            lines.append("- 抽样关注账号近期均保持活跃互动，未发现明显幽灵关注。")

    d = rep.get("digest")
    if d is not None:
        lines.extend(["", "## 二、「今日抖音」纯文字速览（免刷信息流）", ""])
        for sec in d:
            win_label = "近 24 小时" if sec["window_days"] == 1 else f"近 {sec['window_days']} 天（24h 无新内容自动放宽）"
            lines.append(f"### 主题：{sec['topic']}（{win_label}）")
            if not sec["items"]:
                lines.append("- 暂未检索到高赞新内容。")
                lines.append("")
                continue
            for item in sec["items"]:
                src = "口播提炼" if item["brief_source"] == "video_text" else "文案摘要"
                lines.append(
                    f"- **[{item['title']}]({item['url']})** — {item['author']} | 赞 {format_num(item['digg_count'])} | `{src}`"
                )
                lines.append(f"  - 速读：{item['brief']}")
            lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 5: Personal scrolling behavior mirror + 'Today on Douyin' text digest."
    )
    parser.add_argument("--mode", choices=["mirror", "digest", "both"], default="both", help="Run mirror, digest, or both")
    parser.add_argument("--history-limit", type=int, default=60, help="Max watch-history entries to scan (default: 60)")
    parser.add_argument("--digest-topics", type=int, default=3, help="Number of auto-extracted topics for digest (default: 3)")
    parser.add_argument("--topics", default="", help="Optional comma-separated custom topics for digest")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")
    args = parser.parse_args()

    try:
        rep = run_mirror_digest(args)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
