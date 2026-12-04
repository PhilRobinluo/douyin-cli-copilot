#!/usr/bin/env python3
"""Combo 1: Low-follower viral radar & comment pain-point miner (stdlib only)."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    fetch_video_pack_batch,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    normalize_search_item,
    print_error_and_exit,
    run_cli,
    safe_ratio,
    unwrap_response,
)

QUESTION_PATTERNS = re.compile(
    r"([?？]|怎么|如何|请问|能不能|可以吗|为什么|啥意思|求|在哪|哪里|有没有|怎么办|适合|支持|需要|教程|区别|对比|报错|不行|解决)"
)


def _search_all_videos(keyword: str, days: int, sort_type: int, count: int) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    seen_ids = set()
    cursor = 0
    search_id = ""
    max_pages = max(2, (count // 10) + 3)

    for _ in range(max_pages):
        page_count = min(20, max(5, count - len(collected) + 4))
        args = [
            "search",
            "all",
            "--keyword",
            keyword,
            "--count",
            str(page_count),
            "--publish-time",
            str(days),
            "--sort-type",
            str(sort_type),
        ]
        if cursor > 0:
            args.extend(["--cursor", str(cursor)])
        if search_id:
            args.extend(["--search-id", search_id])

        payload = run_cli(args)
        data, _ = unwrap_response(payload)
        if not search_id and data.get("search_id"):
            search_id = str(data.get("search_id"))

        raw_list = data.get("result") or []
        if not isinstance(raw_list, list) or not raw_list:
            break

        for entry in raw_list:
            norm = normalize_search_item(entry)
            if not norm:
                continue
            vid = norm["video_id"]
            if vid in seen_ids:
                continue
            seen_ids.add(vid)
            collected.append(norm)
            if len(collected) >= count:
                break

        has_more = bool(data.get("has_more"))
        next_cursor = int(data.get("cursor") or 0)
        if len(collected) >= count or not has_more or next_cursor <= cursor:
            break
        cursor = next_cursor

    return collected[:count]


def _lookup_author_followers(nickname: str, cache: Dict[str, Optional[int]]) -> Optional[int]:
    key = (nickname or "").strip()
    if not key or key == "未知作者":
        return None
    if key in cache:
        return cache[key]

    try:
        payload = run_cli(["search", "users", "--keyword", key, "--count", "5"], timeout=25)
        data, _ = unwrap_response(payload)
        users = data.get("result") or []
    except DouyinCLIError:
        cache[key] = None
        return None

    best: Optional[int] = None
    if isinstance(users, list):
        for u in users:
            if not isinstance(u, dict):
                continue
            u_nick = str(u.get("nickname") or "").strip()
            fc = u.get("follower_count")
            if isinstance(fc, int) and fc >= 0:
                if u_nick == key:
                    best = fc
                    break
                if best is None and (key.lower() in u_nick.lower() or u_nick.lower() in key.lower()):
                    best = fc
    cache[key] = best
    return best


def _fetch_top_comments(video_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    try:
        payload = run_cli(
            ["comment", "list", "--video-id", str(video_id), "--page-size", str(min(50, max(5, limit)))],
            timeout=25,
        )
        data, _ = unwrap_response(payload, allow_comment_envelope=True)
        comments = data.get("comments") or []
        return comments if isinstance(comments, list) else []
    except DouyinCLIError:
        return []


def _extract_pain_points(comments: List[Dict[str, Any]], anonymizer: Anonymizer, top_k: int = 5) -> List[Dict[str, Any]]:
    scored: List[Tuple[int, int, Dict[str, Any]]] = []
    for c in comments:
        if not isinstance(c, dict):
            continue
        text = clean_one_line(str(c.get("text") or ""), 120)
        if not text:
            continue
        if anonymizer.enabled:
            text = re.sub(r"@[^\s@:：，。！？、]+", "@某用户", text)
        diggs = int(c.get("digg_count") or 0)
        is_q = 1 if QUESTION_PATTERNS.search(text) else 0
        user = c.get("user") if isinstance(c.get("user"), dict) else {}
        scored.append(
            (
                is_q,
                diggs,
                {
                    "text": text,
                    "digg_count": diggs,
                    "is_question": bool(is_q),
                    "_raw_user": str(user.get("nickname") or "匿名读者"),
                },
            )
        )
    scored.sort(key=lambda x: (-x[0], -x[1]))
    results: List[Dict[str, Any]] = []
    for _, _, item in scored[:top_k]:
        raw_u = item.pop("_raw_user")
        item["user"] = anonymizer.commenter(raw_u)
        results.append(item)
    return results


def _classify_item(followers: Optional[int], like_fan_ratio: Optional[float], collect_like_ratio: float, diggs: int) -> str:
    tags: List[str] = []
    if followers is not None and like_fan_ratio is not None:
        if followers <= 50_000 and like_fan_ratio >= 0.5 and diggs >= 500:
            tags.append("低粉黑马")
        elif followers <= 100_000 and like_fan_ratio >= 1.0 and diggs >= 1_000:
            tags.append("破圈黑马")
        elif followers >= 200_000 and like_fan_ratio < 0.1:
            tags.append("大号底盘")
    if collect_like_ratio >= 0.35 and diggs >= 100:
        tags.append("高收藏干货")
    return " / ".join(tags) if tags else "常规表现"


def run_radar(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)
    keyword = args.keyword or ("效率工具" if args.demo else "")
    if not keyword:
        raise DouyinCLIError("Missing --keyword. Example: --keyword 'AI工作流' or run with --demo.")

    if args.demo:
        demo = load_demo_data()
        raw_items = [normalize_search_item(x) for x in demo.get("search_results", [])]
        search_items = [x for x in raw_items if x is not None][: args.count]
        pack_map = {
            vid: normalize_pack_item(entry)
            for vid, entry in (demo.get("video_packs") or {}).items()
        }
        users_lookup = demo.get("users_lookup") or {}
        comments_db = demo.get("comments_by_video") or {}
    else:
        search_items = _search_all_videos(keyword, args.days, args.sort_type, args.count)
        pack_map = fetch_video_pack_batch([x["video_id"] for x in search_items]) if search_items else {}
        users_lookup = {}
        comments_db = {}

    follower_cache: Dict[str, Optional[int]] = {}
    if not args.demo and search_items:
        unique_authors: List[str] = []
        for item in search_items:
            pack = pack_map.get(item["video_id"], {})
            author_raw = (
                pack.get("author_name")
                if pack.get("author_name") and pack.get("author_name") != "未知作者"
                else item["author_name"]
            )
            if author_raw and author_raw != "未知作者" and author_raw not in unique_authors:
                unique_authors.append(author_raw)

        def _fetch_one_user(name: str) -> Tuple[str, Optional[int]]:
            local_cache: Dict[str, Optional[int]] = {}
            return name, _lookup_author_followers(name, local_cache)

        with ThreadPoolExecutor(max_workers=min(4, max(1, len(unique_authors)))) as pool:
            for name, fc in pool.map(_fetch_one_user, unique_authors):
                follower_cache[name] = fc

    enriched: List[Dict[str, Any]] = []

    for item in search_items:
        vid = item["video_id"]
        pack = pack_map.get(vid, {})
        digg = int(pack.get("digg_count") or item.get("digg_count") or 0)
        comment = int(pack.get("comment_count") or item.get("comment_count") or 0)
        collect = int(pack.get("collect_count") or item.get("collect_count") or 0)
        share = int(pack.get("share_count") or item.get("share_count") or 0)
        author_raw = pack.get("author_name") if pack.get("author_name") and pack.get("author_name") != "未知作者" else item["author_name"]
        title = pack.get("title") or item["title"]
        create_time = pack.get("create_time") or item["create_time"]
        share_url = pack.get("share_url") or item["share_url"]

        if args.demo:
            u = users_lookup.get(author_raw)
            followers = int(u["follower_count"]) if isinstance(u, dict) and "follower_count" in u else None
        else:
            followers = _lookup_author_followers(author_raw, follower_cache)

        like_fan_ratio = safe_ratio(digg, followers) if followers and followers > 0 else None
        collect_like_ratio = safe_ratio(collect, digg)
        share_like_ratio = safe_ratio(share, digg)
        tag = _classify_item(followers, like_fan_ratio, collect_like_ratio, digg)

        # Rank score prioritizes high like/follower ratio + strong collect ratio
        if like_fan_ratio is not None:
            score = like_fan_ratio * (1.0 + collect_like_ratio) * (1.0 if digg >= 100 else 0.3)
        else:
            score = (digg / 10000.0) * (1.0 + collect_like_ratio) * 0.1

        enriched.append(
            {
                "video_id": vid,
                "title": clean_one_line(title, 54),
                "author": anonymizer.author(author_raw),
                "followers": followers,
                "digg_count": digg,
                "comment_count": comment,
                "collect_count": collect,
                "share_count": share,
                "like_fan_ratio": round(like_fan_ratio, 4) if like_fan_ratio is not None else None,
                "collect_like_ratio": round(collect_like_ratio, 3),
                "share_like_ratio": round(share_like_ratio, 3),
                "tag": tag,
                "create_time": format_ts(create_time, "%Y-%m-%d"),
                "url": share_url,
                "_score": score,
            }
        )

    enriched.sort(key=lambda x: (-x["_score"], -x["digg_count"]))

    comment_insights: List[Dict[str, Any]] = []
    top_n = max(0, min(args.with_comments, len(enriched)))
    top_rows = enriched[:top_n]
    fetched_comments: Dict[str, List[Dict[str, Any]]] = {}
    if args.demo:
        for row in top_rows:
            fetched_comments[row["video_id"]] = comments_db.get(row["video_id"], [])
    elif top_rows:
        with ThreadPoolExecutor(max_workers=min(3, len(top_rows))) as pool:
            futs = [(row["video_id"], pool.submit(_fetch_top_comments, row["video_id"], 25)) for row in top_rows]
            for vid, fut in futs:
                fetched_comments[vid] = fut.result()

    for row in top_rows:
        vid = row["video_id"]
        cmts = fetched_comments.get(vid, [])
        pain_points = _extract_pain_points(cmts, anonymizer, top_k=4)
        comment_insights.append(
            {
                "video_id": vid,
                "title": row["title"],
                "author": row["author"],
                "pain_points": pain_points,
            }
        )

    for row in enriched:
        row.pop("_score", None)

    return {
        "mode": "demo" if args.demo else "live",
        "keyword": keyword,
        "days": args.days,
        "anonymized": args.anonymize,
        "total_found": len(enriched),
        "rankings": enriched,
        "comment_insights": comment_insights,
    }


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    mode_tag = "[DEMO 离线示例]" if report["mode"] == "demo" else "[LIVE 实测]"
    lines.append(f"# 低粉黑马爆款雷达：{report['keyword']} {mode_tag}")
    lines.append("")
    lines.append(
        f"- 时间窗：近 {report['days']} 天（0=不限） | 采样视频：{report['total_found']} 条 | 匿名化：{'已开启' if report['anonymized'] else '关闭'}"
    )
    lines.append("")

    if not report["rankings"]:
        lines.append("未检索到符合条件的视频条目。建议放宽 `--days 180` 或更换更通用的关键词。")
        return "\n".join(lines)

    lines.append("## 黑马榜单（按赞粉比与收藏含金量综合排序）")
    lines.append("")
    lines.append("| 排名 | 标题 | 作者 | 粉丝 | 点赞 | 收藏 | 赞粉比 | 藏赞比 | 诊断标签 | 原链 |")
    lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- | :--- |")
    for idx, r in enumerate(report["rankings"], 1):
        fan_str = format_num(r["followers"]) if r["followers"] is not None else "未查到"
        if r["like_fan_ratio"] is None:
            lfr_str = "-"
        elif 0 < r["like_fan_ratio"] < 0.01:
            lfr_str = "<0.01x"
        else:
            lfr_str = f"{r['like_fan_ratio']:.2f}x"
        clr_str = format_pct(r["collect_like_ratio"])
        title_safe = r["title"].replace("|", "/")
        author_safe = r["author"].replace("|", "/")
        lines.append(
            f"| {idx} | {title_safe} | {author_safe} | {fan_str} | {format_num(r['digg_count'])} | "
            f"{format_num(r['collect_count'])} | {lfr_str} | {clr_str} | {r['tag']} | [查看]({r['url']}) |"
        )

    if report["comment_insights"]:
        lines.append("")
        lines.append("## Top 爆款评论区高频追问与痛点")
        for insight in report["comment_insights"]:
            lines.append("")
            lines.append(f"### {insight['title']}（{insight['author']}）")
            pts = insight["pain_points"]
            if not pts:
                lines.append("- 暂无可提取的公开高赞评论。")
                continue
            for p in pts:
                kind = "追问/痛点" if p["is_question"] else "高赞反馈"
                lines.append(f"- [{kind} | 赞 {format_num(p['digg_count'])}] {p['user']}：{p['text']}")

    lines.append("")
    lines.append("> 判读提示：赞粉比 >= 0.5x 且粉丝 < 5 万通常代表内容选题自带破圈张力；藏赞比 >= 35% 代表教程/工具价值极强，适合切入同题更透彻的实操版。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 1: Low-follower viral radar + comment pain-point miner (douyin-cli-copilot)."
    )
    parser.add_argument("--keyword", default="", help="Search keyword (required in live mode)")
    parser.add_argument("--days", type=int, default=7, choices=[0, 1, 7, 180], help="Publish window: 0=any, 1, 7, 180")
    parser.add_argument("--sort-type", type=int, default=1, choices=[0, 1, 2], help="0=relevance, 1=likes, 2=newest")
    parser.add_argument("--count", type=int, default=15, help="Number of video items to scan (default: 15)")
    parser.add_argument("--with-comments", type=int, default=3, help="Fetch comments for top N viral videos (default: 3)")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator and commenter nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data (zero login)")
    args = parser.parse_args()

    try:
        report = run_radar(args)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(report))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
