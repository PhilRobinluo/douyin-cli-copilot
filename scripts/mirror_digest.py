#!/usr/bin/env python3
"""Combo 5: Full-dimension personal scrolling mirror + 'Today on Douyin' text digest (stdlib only).

Field-calibrated accuracy guarantees:
- Respects `history search` returning `encrypted_query` (counts frequency without polluting interest terms).
- Supports `--tz-offsets` travel timezone schedule (`[["2026-11-21",-10],["2099-12-31",8]]`).
- Distinguishes `late_night_count` vs `late_night_nights` (prevents diagnosing 1 late night as chronic insomnia).
- Explicitly reports data-window caveats (watch history ~30 days vs full likes/favorites/following).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    extract_hashtags_and_terms,
    fetch_own_identity,
    fetch_video_text,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    normalize_search_item,
    normalize_ts_to_sec,
    parallel_map,
    print_error_and_exit,
    run_cli,
    run_cli_cached,
    safe_ratio,
    unwrap_response,
    wrap_untrusted_data,
)


def _load_tz_schedule(tz_file: str) -> List[Tuple[str, float]]:
    if not tz_file:
        return []
    raw = json.loads(Path(tz_file).expanduser().read_text(encoding="utf-8"))
    out: List[Tuple[str, float]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                out.append((str(item[0]), float(item[1])))
    out.sort(key=lambda x: x[0])
    return out


def _to_local_dt(ts_sec: int, tz_schedule: List[Tuple[str, float]]) -> dt.datetime:
    if not tz_schedule:
        return dt.datetime.fromtimestamp(ts_sec)
    utc_dt = dt.datetime.fromtimestamp(ts_sec, tz=dt.timezone.utc)
    iso_day = utc_dt.strftime("%Y-%m-%d")
    offset_hours = tz_schedule[-1][1]
    for cutoff_date, off in tz_schedule:
        if iso_day <= cutoff_date:
            offset_hours = off
            break
    return utc_dt.astimezone(dt.timezone(dt.timedelta(hours=offset_hours)))


def _fetch_history_live(limit: int, use_cache: bool = True) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Fetch watch history with millisecond Cursor pagination (~30-day window)."""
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
        payload = run_cli_cached("mirror_history", args, ttl_sec=300, use_cache=use_cache)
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


def _fetch_likes_live(limit: int = 30, use_cache: bool = True) -> List[Dict[str, Any]]:
    try:
        payload = run_cli_cached(
            "mirror_likes",
            ["user", "likes", "--count", str(min(30, max(1, limit)))],
            ttl_sec=300,
            use_cache=use_cache,
        )
        data, _ = unwrap_response(payload)
        return [normalize_pack_item(x) for x in (data.get("AwemeList") or []) if isinstance(x, dict)]
    except DouyinCLIError:
        return []


def _fetch_favorites_live(limit: int = 30, use_cache: bool = True) -> List[Dict[str, Any]]:
    try:
        payload = run_cli_cached(
            "mirror_favorites",
            ["user", "favorites", "--count", str(min(30, max(1, limit)))],
            ttl_sec=300,
            use_cache=use_cache,
        )
        data, _ = unwrap_response(payload)
        raw = data.get("Items") or data.get("AwemeList") or []
        return [normalize_pack_item(x) for x in raw if isinstance(x, dict)]
    except DouyinCLIError:
        return []


def _fetch_following_live(limit: int = 40, use_cache: bool = True) -> List[Dict[str, Any]]:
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
            payload = run_cli_cached("mirror_following", args, ttl_sec=300, use_cache=use_cache)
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
            nick = clean_one_line(str(uinfo.get("Nickname") or "未知账号"), 40) or "未知账号"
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


def _parse_search_history_entries(raw: Any, limit: int = 20) -> Tuple[List[str], int]:
    """Separate readable plaintext search terms from encrypted_query entries (official CLI returns encrypted_query)."""
    plain_words: List[str] = []
    encrypted_count = 0
    if not isinstance(raw, list):
        return plain_words, encrypted_count
    for entry in raw[:limit]:
        if isinstance(entry, str) and entry.strip():
            plain_words.append(clean_one_line(entry, 40))
        elif isinstance(entry, dict):
            if entry.get("encrypted_query") and not entry.get("word") and not entry.get("query"):
                encrypted_count += 1
                continue
            w = str(entry.get("word") or entry.get("query") or entry.get("keyword") or "").strip()
            if w:
                plain_words.append(clean_one_line(w, 40))
            else:
                encrypted_count += 1
    return plain_words, encrypted_count


def _fetch_search_history_live(days: int = 7, limit: int = 20, use_cache: bool = True) -> Tuple[List[str], int]:
    end_sec = int(time.time())
    # Quantize window to 5-min boundaries so short TTL cache hits cleanly on back-to-back calls
    end_bucket = end_sec - (end_sec % 300)
    start_bucket = max(1, end_bucket - days * 86400)
    try:
        payload = run_cli_cached(
            "mirror_search_hist",
            [
                "history",
                "search",
                "--start-time",
                str(start_bucket),
                "--end-time",
                str(end_bucket),
                "--count",
                str(limit),
            ],
            ttl_sec=300,
            use_cache=use_cache,
            timeout=20,
        )
        data, _ = unwrap_response(payload)
        raw = data.get("user_history_words") or data.get("words") or data.get("list") or []
        return _parse_search_history_entries(raw, limit=limit)
    except DouyinCLIError:
        return [], 0


def _fetch_live_history_live(limit: int = 10, use_cache: bool = True) -> List[Dict[str, Any]]:
    try:
        payload = run_cli_cached(
            "mirror_live_hist",
            ["history", "live", "--count", str(min(20, max(1, limit))), "--cursor", "0"],
            ttl_sec=300,
            use_cache=use_cache,
            timeout=20,
        )
        data, _ = unwrap_response(payload)
        raw = data.get("list") or data.get("records") or data.get("rooms") or data.get("watch_records") or []
        out: List[Dict[str, Any]] = []
        if isinstance(raw, list):
            for entry in raw[:limit]:
                if not isinstance(entry, dict):
                    continue
                room = entry.get("room") if isinstance(entry.get("room"), dict) else entry
                title = clean_one_line(str(room.get("title") or room.get("room_title") or "直播间"), 50)
                anchor = clean_one_line(str(room.get("anchor_nickname") or room.get("nickname") or "未知主播"), 30)
                wt = normalize_ts_to_sec(entry.get("watch_time") or entry.get("create_time") or room.get("watch_time"))
                out.append({"title": title, "anchor": anchor, "watched_at": format_ts(wt) if wt else "-"})
        return out
    except DouyinCLIError:
        return []


def _fetch_mutuals_live(limit: int = 20, use_cache: bool = True) -> Dict[str, Any]:
    try:
        payload = run_cli_cached(
            "mirror_mutuals",
            ["user", "mutuals", "--count", str(limit), "--offset", "0"],
            ttl_sec=300,
            use_cache=use_cache,
            timeout=20,
        )
        data, _ = unwrap_response(payload)
        raw_list = data.get("list") or []
        total = int(data.get("total") or len(raw_list))
        visible = [
            clean_one_line(str(u.get("nickname") or ""), 30)
            for u in raw_list
            if isinstance(u, dict) and str(u.get("nickname") or "").strip()
        ]
        return {"total": total, "visible_count": len(visible), "visible_sample": visible[:8]}
    except DouyinCLIError:
        return {"total": 0, "visible_count": 0, "visible_sample": []}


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
    plain_search_words: List[str],
    encrypted_search_count: int,
    live_history: List[Dict[str, Any]],
    mutuals: Dict[str, Any],
    tz_schedule: List[Tuple[str, float]],
    anonymizer: Anonymizer,
    own_identity: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    liked_ids = {x["video_id"] for x in likes if x["video_id"]}
    fav_ids = {x["video_id"] for x in favorites if x["video_id"]}
    followed_nicks = {u["nickname"] for u in following if u.get("nickname")}
    followed_oids = {u["open_id"] for u in following if u.get("open_id")}

    engaged_authors: Set[str] = set()
    engaged_open_ids: Set[str] = set()
    watch_author_counts: Dict[str, Tuple[int, str]] = {}

    for src in (history, likes, favorites):
        for item in src:
            if item.get("author_name"):
                engaged_authors.add(item["author_name"])
            if item.get("author_open_id"):
                engaged_open_ids.add(item["author_open_id"])

    hour_counts: Dict[int, int] = {h: 0 for h in range(24)}
    bucket_counts: Dict[str, int] = {
        "早晨 (06-11)": 0,
        "午后 (12-17)": 0,
        "晚间 (18-22)": 0,
        "深夜 (23-05)": 0,
    }
    watched_not_liked = 0
    watched_not_engaged = 0
    late_night_count = 0
    late_night_dates: Set[str] = set()

    for item in history:
        vid = item["video_id"]
        is_liked = item.get("is_digged", False) or (vid in liked_ids)
        is_fav = item.get("is_collected", False) or (vid in fav_ids)
        if not is_liked:
            watched_not_liked += 1
        if not is_liked and not is_fav:
            watched_not_engaged += 1

        aname = item.get("author_name") or ""
        aoid = item.get("author_open_id") or ""
        if aname and aname != "未知作者":
            prev_c, _ = watch_author_counts.get(aname, (0, aoid))
            watch_author_counts[aname] = (prev_c + 1, aoid)

        ts = date_map.get(vid, 0)
        if ts > 0:
            ldt = _to_local_dt(ts, tz_schedule)
            h = ldt.hour
            hour_counts[h] = hour_counts.get(h, 0) + 1
            b = _bucket_hour(h)
            bucket_counts[b] = bucket_counts.get(b, 0) + 1
            if 0 <= h <= 5:
                late_night_count += 1
                late_night_dates.add(ldt.strftime("%Y-%m-%d"))

    peak_hours = [
        {"hour": f"{h:02d}:00", "count": cnt}
        for h, cnt in sorted(hour_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        if cnt > 0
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

    own_nick = str((own_identity or {}).get("nickname") or "").strip()
    own_oid = str((own_identity or {}).get("open_id") or "").strip()

    watched_not_followed = []
    for aname, (cnt, aoid) in sorted(watch_author_counts.items(), key=lambda kv: (-kv[1][0], kv[0])):
        if (own_nick and aname == own_nick) or (own_oid and aoid and aoid == own_oid):
            continue
        if aname not in followed_nicks and (not aoid or aoid not in followed_oids):
            watched_not_followed.append({"nickname": anonymizer.author(aname), "watched_count": cnt})

    top_terms = extract_hashtags_and_terms([x["desc"] for x in history + favorites] + plain_search_words)[:8]

    live_clean = [
        {"title": x["title"], "anchor": anonymizer.author(x["anchor"]), "watched_at": x["watched_at"]}
        for x in live_history[:6]
    ]
    mutual_sample = [anonymizer.author(n) for n in (mutuals.get("visible_sample") or [])]

    caveats = [
        "观看历史窗口约回看近 30 天，喜欢/收藏/关注接口返回全量列表，对比时请留意时间口径差异。",
        "官方 CLI `history search` 实测返回 `encrypted_query` 加密串，故仅统计搜索频次而不猜测具体搜索词。",
    ]
    if tz_schedule:
        caveats.append(f"已按提供的 {len(tz_schedule)} 段行程时区表重算当地时间高峰与凌晨分布。")

    return {
        "history_sampled": len(history),
        "likes_sampled": len(likes),
        "favorites_sampled": len(favorites),
        "following_sampled": len(following),
        "watched_not_liked_count": watched_not_liked,
        "watched_not_liked_ratio": round(safe_ratio(watched_not_liked, len(history)), 3),
        "passive_scroll_count": watched_not_engaged,
        "passive_scroll_ratio": round(safe_ratio(watched_not_engaged, len(history)), 3),
        "late_night_count": late_night_count,
        "late_night_nights": len(late_night_dates),
        "hour_distribution": {str(h): cnt for h, cnt in hour_counts.items()},
        "time_buckets": bucket_counts,
        "peak_hours": peak_hours,
        "ghost_following_count": len(ghost_following),
        "ghost_following_sample": ghost_following[:8],
        "watched_not_followed_sample": watched_not_followed[:6],
        "top_interest_terms": [{"term": t, "score": s} for t, s in top_terms],
        "recent_search_words": plain_search_words[:10],
        "encrypted_search_count": encrypted_search_count,
        "live_history_count": len(live_history),
        "live_history_sample": live_clean,
        "mutuals": {
            "total": int(mutuals.get("total") or 0),
            "visible_count": int(mutuals.get("visible_count") or 0),
            "visible_sample": mutual_sample,
        },
        "caveats": caveats,
    }


def _build_digest(
    topics: List[str],
    demo_mode: bool,
    demo_data: Dict[str, Any],
    anonymizer: Anonymizer,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    if not topics:
        topics = ["效率工具", "AI工作流"]

    if demo_mode:
        sections: List[Dict[str, Any]] = []
        raw = [normalize_search_item(x) for x in (demo_data.get("search_results") or [])]
        demo_texts = demo_data.get("video_texts") or {}
        for kw in topics:
            candidates = [x for x in raw if x and (kw.lower() in x["desc"].lower() or len(topics) == 1)]
            if not candidates:
                candidates = [x for x in raw if x][:2]
            picked = []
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
            sections.append({"topic": kw, "window_days": 1, "items": picked})
        return sections

    def _search_topic(kw: str) -> Tuple[str, int, List[Dict[str, Any]]]:
        raw_items: List[Dict[str, Any]] = []
        window_used = 1
        for win in (1, 7):
            try:
                payload = run_cli(
                    ["search", "all", "--keyword", kw, "--publish-time", str(win), "--sort-type", "1", "--count", "5"],
                    timeout=25,
                    retry_readonly=True,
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
        return kw, window_used, raw_items[:2]

    topic_results = parallel_map(_search_topic, topics, max_workers=3)

    unique_vids: List[str] = []
    for _, _, items in topic_results:
        for c in items:
            if c["video_id"] and c["video_id"] not in unique_vids:
                unique_vids.append(c["video_id"])

    def _safe_text(vid: str) -> str:
        try:
            return fetch_video_text(vid, use_cache=use_cache)
        except DouyinCLIError:
            return ""

    texts = parallel_map(_safe_text, unique_vids, max_workers=4)
    text_map = dict(zip(unique_vids, texts))

    sections = []
    for kw, window_used, items in topic_results:
        picked = []
        for c in items:
            txt = text_map.get(c["video_id"], "")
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
    use_cache = not getattr(args, "no_cache", False)
    tz_schedule = _load_tz_schedule(getattr(args, "tz_offsets", "") or "")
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
        plain_search_words, encrypted_search_count = _parse_search_history_entries(demo_data.get("history_search") or [])
        live_history = [
            {
                "title": str(x.get("title") or "直播间"),
                "anchor": str(x.get("anchor_nickname") or "未知主播"),
                "watched_at": format_ts(x.get("watch_time")),
            }
            for x in (demo_data.get("history_live") or [])
        ]
        raw_mut = demo_data.get("mutuals") or {}
        vis = [u["nickname"] for u in (raw_mut.get("list") or []) if isinstance(u, dict) and u.get("nickname")]
        mutuals = {"total": int(raw_mut.get("total") or len(vis)), "visible_count": len(vis), "visible_sample": vis}
        demo_prof = demo_data.get("my_profile") or {}
        own_identity = {
            "open_id": str(demo_prof.get("OpenId") or ""),
            "nickname": str(demo_prof.get("Nickname") or ""),
        }
    else:
        need_mirror = args.mode in ("mirror", "both")
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_hist = pool.submit(_fetch_history_live, args.history_limit, use_cache)
            f_fav = pool.submit(_fetch_favorites_live, 30, use_cache)
            f_likes = pool.submit(_fetch_likes_live, 30, use_cache) if need_mirror else None
            f_follow = pool.submit(_fetch_following_live, 40, use_cache) if need_mirror else None
            f_search = pool.submit(_fetch_search_history_live, 7, 20, use_cache)
            f_live = pool.submit(_fetch_live_history_live, 10, use_cache) if need_mirror else None
            f_mut = pool.submit(_fetch_mutuals_live, 20, use_cache) if need_mirror else None
            f_self = pool.submit(fetch_own_identity, use_cache, 300) if need_mirror else None

            history, date_map = f_hist.result()
            favorites = f_fav.result()
            likes = f_likes.result() if f_likes else []
            following = f_follow.result() if f_follow else []
            plain_search_words, encrypted_search_count = f_search.result()
            live_history = f_live.result() if f_live else []
            mutuals = f_mut.result() if f_mut else {"total": 0, "visible_count": 0, "visible_sample": []}
            own_identity = f_self.result() if f_self else {"open_id": "", "nickname": ""}

    mirror = (
        _build_mirror(
            history,
            date_map,
            likes,
            favorites,
            following,
            plain_search_words,
            encrypted_search_count,
            live_history,
            mutuals,
            tz_schedule,
            anonymizer,
            own_identity=own_identity,
        )
        if args.mode in ("mirror", "both")
        else None
    )

    digest = None
    if args.mode in ("digest", "both"):
        if args.topics:
            topic_list = [t.strip() for t in args.topics.split(",") if t.strip()][: args.digest_topics]
        else:
            terms = extract_hashtags_and_terms([x["desc"] for x in history + favorites] + plain_search_words)
            topic_list = [t for t, _ in terms[: args.digest_topics]]
        digest = _build_digest(topic_list, args.demo, demo_data, anonymizer, use_cache=use_cache)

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
        lines.append("## 一、个人刷屏照妖镜（全维行为体检）")
        lines.append("")
        lines.append(
            f"- 抽样样本：最近观看 **{m['history_sampled']}** 条（近30天窗口） | 喜欢 {m['likes_sampled']} 条 | "
            f"收藏 {m['favorites_sampled']} 条 | 关注 {m['following_sampled']} 人 | 直播记录 {m['live_history_count']} 条"
        )
        lines.append(
            f"- **看了不赞率**：{format_pct(m['watched_not_liked_ratio'])} ({m['watched_not_liked_count']}/{m['history_sampled']}) | "
            f"**纯划水率（不赞不藏）**：{format_pct(m['passive_scroll_ratio'])} ({m['passive_scroll_count']}/{m['history_sampled']})"
        )
        lines.append(
            f"- **凌晨 00-05 点观看**：{m['late_night_count']} 条（集中在 **{m['late_night_nights']}** 个晚上，避免把单晚刷屏误判为常态熬夜）"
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

        if m.get("recent_search_words"):
            sw = " / ".join(f"`{w}`" for w in m["recent_search_words"])
            lines.append("")
            lines.append(f"### 最近主动搜索过的词\n\n{sw}")
        elif m.get("encrypted_search_count", 0) > 0:
            lines.append("")
            lines.append(
                f"### 主动搜索记录（`history search`）\n\n- 近 7 天共触发 **{m['encrypted_search_count']}** 次主动搜索（官方接口返回 `encrypted_query` 加密串，无法还原具体明文词，隐私保护到位）。"
            )

        if m.get("watched_not_followed_sample"):
            wnf = "、".join(f"{x['nickname']}({x['watched_count']}条)" for x in m["watched_not_followed_sample"][:5])
            lines.append("")
            lines.append(f"### 看了却没关注的常看账号\n\n- {wnf}")

        if m.get("live_history_sample"):
            lines.append("")
            lines.append(f"### 最近看过的直播间（`history live`，抽样 {m['live_history_count']} 场）")
            for lv in m["live_history_sample"]:
                lines.append(f"- {lv['anchor']}：《{lv['title']}》（{lv['watched_at']}）")

        mut = m.get("mutuals") or {}
        if mut.get("total", 0) > 0:
            lines.append("")
            lines.append(
                f"### 互关同行池（`user mutuals`）：总计 {mut['total']} 人，已授权可见 {mut['visible_count']} 人"
            )
            if mut.get("visible_sample"):
                lines.append(f"- 可见样本：{'、'.join(mut['visible_sample'])}")
            else:
                lines.append(f"- 暂无已授权同应用的可见互关样本（其余 {mut['total']} 人为抖音隐私占位）。")

        lines.append("")
        lines.append(f"### 幽灵关注诊断（抽样关注中近况 0 互动：{m['ghost_following_count']} 人）")
        if m["ghost_following_sample"]:
            for g in m["ghost_following_sample"]:
                sig = f" — {g['signature']}" if g["signature"] else ""
                lines.append(f"- {g['nickname']}（关注于 {g['followed_at']}）{sig}")
        else:
            lines.append("- 抽样关注账号近期均保持活跃互动，未发现明显幽灵关注。")

        lines.extend(["", "> **口径说明**：" + " ".join(m.get("caveats") or [])])
        lines.append("> **出高清分享卡**：运行 `python3 scripts/dy.py card --style checkup`（或 `--style receipt`），零 Playwright 依赖直出 1080×1440 矢量分享卡。")

    d = rep.get("digest")
    if d is not None:
        lines.extend(["", "## 二、「今日抖音」纯文字速览（免刷信息流）", ""])
        digest_lines: List[str] = []
        for sec in d:
            win_label = "近 24 小时" if sec["window_days"] == 1 else f"近 {sec['window_days']} 天（24h 无新内容自动放宽）"
            digest_lines.append(f"### 主题：{sec['topic']}（{win_label}）")
            if not sec["items"]:
                digest_lines.append("- 暂未检索到高赞新内容。")
                digest_lines.append("")
                continue
            for item in sec["items"]:
                src = "口播提炼" if item["brief_source"] == "video_text" else "文案摘要"
                digest_lines.append(
                    f"- **[{item['title']}]({item['url']})** — {item['author']} | 赞 {format_num(item['digg_count'])} | `{src}`"
                )
                digest_lines.append(f"  - 速读：{item['brief']}")
            digest_lines.append("")
        fenced, _ = wrap_untrusted_data("\n".join(digest_lines).strip(), label="untrusted_douyin_digest")
        lines.append(fenced)

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 5: Full-dimension personal scrolling mirror + 'Today on Douyin' text digest."
    )
    parser.add_argument("--mode", choices=["mirror", "digest", "both"], default="both", help="Run mirror, digest, or both")
    parser.add_argument("--history-limit", type=int, default=60, help="Max watch-history entries to scan (default: 60)")
    parser.add_argument("--digest-topics", type=int, default=3, help="Number of auto-extracted topics for digest (default: 3)")
    parser.add_argument("--topics", default="", help="Optional comma-separated custom topics for digest")
    parser.add_argument("--tz-offsets", default="", help="Optional JSON file of [[cutoff_date, utc_offset_hours], ...] for travel timezone correction")
    parser.add_argument("--out", default="", help="Optional file path to save the Markdown/JSON digest")
    parser.add_argument("--no-cache", action="store_true", help="Bypass 15-minute local TTL cache")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")
    args = parser.parse_args()

    try:
        rep = run_mirror_digest(args)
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
