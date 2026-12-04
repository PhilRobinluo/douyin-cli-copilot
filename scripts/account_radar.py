#!/usr/bin/env python3
"""Combo 8: Peer creator account deep operations benchmark & Watchlist Delta Monitor (pure official CLI, stdlib only).

BOUNDARY TRANSPARENCY:
- Official `douyin-open-cli` has NO command to list another user's full profile timeline or query by `sec_uid`.
- This module strictly stays within official CLI read-only APIs (`search users` + `search all` + `video get`),
  uses optional `--hint` domain keywords + `OpenUserId` majority vote to disambiguate same-name creators,
  supports persistent peer watchlists (`watch-add` / `watch-list` / `watch-remove` / `watch-scan`) stored under
  user state dir (never inside the git repo), and explicitly labels metrics as "high-engagement search sample".
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
import time
from pathlib import Path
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
    run_cli_cached,
    safe_ratio,
    state_dir,
    unwrap_response,
    wrap_untrusted_data,
)

TITLE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("系列栏目型（【…】/第N期）", re.compile(r"(【[^】]{2,16}】|第\s*\d+\s*[期集课]|EP\s*\d+|#\S+实战)", re.IGNORECASE)),
    ("数字清单型（3个/5步/30秒）", re.compile(r"(\d+\s*[个步条种套招秒分钟小时天招万亿]|Top\s*\d+|[一二两三四五六七八九十]\s*[个步条种套招])", re.IGNORECASE)),
    ("痛点反问/揭秘型（为什么/怎么）", re.compile(r"(为什么|为啥|怎么|如何|到底|凭什么|[?？])")),
    ("避坑警示/反常识型（别再/误区）", re.compile(r"(别再|不要再|避坑|误区|翻车|踩坑|真话|真相|不吹不黑|千万别)")),
    ("对比/实测验证型（对比/实测）", re.compile(r"(实测|对比|评测|拆解|复盘|亲测|零基础|手把手|开源)")),
]

WATCH_SUBCOMMANDS = {"watch-add", "watch-list", "watch-remove", "watch-scan"}


def _median_int(values: List[int]) -> int:
    if not values:
        return 0
    return int(round(statistics.median(values)))


def _median_float(values: List[float]) -> float:
    if not values:
        return 0.0
    return float(statistics.median(values))


def _hint_tokens(hint: str) -> List[str]:
    return [t.strip().lower() for t in re.split(r"[\s,，、/|]+", hint or "") if t.strip()]


def _hint_match_score(text: str, tokens: List[str]) -> int:
    if not tokens or not text:
        return 0
    low = text.lower()
    return sum(1 for t in tokens if t in low)


def _validate_account_query(raw_query: str) -> None:
    if not raw_query:
        raise DouyinCLIError("Missing --account <昵称>. Example: --account '某创作者昵称' (or pass --demo).")
    if "v.douyin.com" in raw_query or "douyin.com/user/" in raw_query or "MS4wLjABAAAA" in raw_query:
        raise DouyinCLIError(
            "官方 CLI 边界说明：`douyin-open-cli search users` 不支持主页链接或 `sec_uid` 查询（会报 invalid keyword）。"
            "请直接传入该博主的准确昵称，例如：`python3 scripts/dy.py account --account '<博主昵称>' --hint '<领域词>'`。"
        )


def _search_user_candidates_live(nickname: str, use_cache: bool = True) -> List[Dict[str, Any]]:
    payload = run_cli_cached(
        "account_users",
        ["search", "users", "--keyword", nickname, "--count", "10"],
        ttl_sec=300,
        use_cache=use_cache,
        timeout=25,
    )
    data, _ = unwrap_response(payload)
    raw_users = data.get("result") or []
    out: List[Dict[str, Any]] = []
    if isinstance(raw_users, list):
        for u in raw_users:
            if not isinstance(u, dict):
                continue
            nick = clean_one_line(str(u.get("nickname") or ""), 50)
            if not nick:
                continue
            out.append(
                {
                    "nickname": nick,
                    "follower_count": u.get("follower_count") if isinstance(u.get("follower_count"), int) else None,
                    "following_count": u.get("following_count") if isinstance(u.get("following_count"), int) else None,
                    "signature": clean_one_line(str(u.get("signature") or ""), 80),
                }
            )
    return out


def _pick_target_candidate(candidates: List[Dict[str, Any]], query: str, hint: str = "") -> Dict[str, Any]:
    if not candidates:
        return {"nickname": query, "follower_count": None, "signature": ""}
    tokens = _hint_tokens(hint)
    exact = [c for c in candidates if c["nickname"] == query]
    pool = exact if exact else candidates
    if tokens:
        scored = sorted(
            enumerate(pool),
            key=lambda kv: (-_hint_match_score(f"{kv[1].get('nickname', '')} {kv[1].get('signature', '')}", tokens), kv[0]),
        )
        return scored[0][1]
    return pool[0]


def _run_search_pass(
    keyword: str,
    pages: int,
    sort_type: int,
    publish_time: int,
    use_cache: bool,
) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    seen = set()
    cursor = 0
    search_id = ""

    for _ in range(max(1, min(6, pages))):
        args = [
            "search",
            "all",
            "--keyword",
            keyword,
            "--count",
            "20",
            "--publish-time",
            str(publish_time),
            "--sort-type",
            str(sort_type),
        ]
        if cursor > 0:
            args.extend(["--cursor", str(cursor)])
        if search_id:
            args.extend(["--search-id", search_id])
        payload = run_cli_cached("account_search", args, ttl_sec=300, use_cache=use_cache, timeout=30)
        data, _ = unwrap_response(payload)
        if not search_id and data.get("search_id"):
            search_id = str(data.get("search_id"))
        raw = data.get("result") or []
        if not isinstance(raw, list) or not raw:
            break
        for entry in raw:
            norm = normalize_search_item(entry)
            if not norm:
                continue
            vid = norm["video_id"]
            if vid in seen:
                continue
            seen.add(vid)
            collected.append(norm)
        if not data.get("has_more"):
            break
        next_cursor = int(data.get("cursor") or 0)
        if next_cursor <= cursor:
            break
        cursor = next_cursor

    return collected


def _search_account_works_live(
    nickname: str,
    pages: int = 3,
    hint: str = "",
    publish_time: int = 0,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    tokens = _hint_tokens(hint)
    primary_kw = f"{nickname} {hint}".strip() if hint.strip() else nickname

    collected: List[Dict[str, Any]] = []
    seen = set()

    def _absorb(items: List[Dict[str, Any]]) -> None:
        for item in items:
            vid = item["video_id"]
            if vid and vid not in seen:
                seen.add(vid)
                collected.append(item)

    # Pass 1: primary relevance search (with hint if provided)
    _absorb(_run_search_pass(primary_kw, pages=pages, sort_type=0, publish_time=publish_time, use_cache=use_cache))

    def _match_author(pool: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        exact_hits = [x for x in pool if x["author_name"] == nickname]
        return exact_hits if exact_hits else [x for x in pool if nickname.lower() in x["author_name"].lower()]

    candidates = _match_author(collected)

    # Pass 2: high-like secondary search when same-name noise leaves < 6 works
    if len(candidates) < 6:
        _absorb(_run_search_pass(primary_kw, pages=min(2, pages), sort_type=1, publish_time=publish_time, use_cache=use_cache))
        candidates = _match_author(collected)

    # Pass 3: if hint was overly narrow (< 4 works), supplement with bare nickname high-like search
    if hint.strip() and len(candidates) < 4:
        _absorb(_run_search_pass(nickname, pages=min(2, pages), sort_type=1, publish_time=publish_time, use_cache=use_cache))
        candidates = _match_author(collected)

    if not candidates:
        return []

    pack_map = fetch_video_pack_batch([x["video_id"] for x in candidates[:40]])
    packs = [pack_map[x["video_id"]] for x in candidates if x["video_id"] in pack_map]
    if not packs:
        return candidates

    # Cluster by OpenUserId: prefer cluster matching `--hint` tokens first, then majority vote
    oid_groups: Dict[str, List[Dict[str, Any]]] = {}
    for p in packs:
        oid = p.get("author_open_id") or ""
        if oid:
            oid_groups.setdefault(oid, []).append(p)
    if oid_groups:
        def _oid_rank(kv: Tuple[str, List[Dict[str, Any]]]) -> Tuple[int, int]:
            grp = kv[1]
            hint_hits = (
                sum(_hint_match_score(f"{w.get('title', '')} {w.get('desc', '')}", tokens) for w in grp)
                if tokens
                else 0
            )
            return (hint_hits, len(grp))

        dominant_oid = max(oid_groups.items(), key=_oid_rank)[0]
        filtered = [p for p in packs if not p.get("author_open_id") or p.get("author_open_id") == dominant_oid]
        if filtered:
            return filtered
    return packs


def _extract_series_label(title: str, desc: str) -> str:
    combined = f"{title} {desc}"
    m = re.search(r"【([\u4e00-\u9fffA-Za-z0-9_\-]{2,12}?)(?:\s*\d+)?】", combined)
    if m:
        return m.group(1).strip()
    generic = {"抖音", "日常", "分享", "干货", "教程", "效率工具", "推荐", "避坑", "热门"}
    tags = [t.strip() for t in re.findall(r"#([\u4e00-\u9fffA-Za-z0-9_\-]{2,14})", combined) if t.strip() not in generic]
    if tags:
        return f"#{tags[0]}"
    return ""


def _analyze_series(works: List[Dict[str, Any]]) -> Dict[str, Any]:
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    raw_labels: List[Tuple[Dict[str, Any], str]] = []
    for w in works:
        lbl = _extract_series_label(w["title"], w["desc"])
        raw_labels.append((w, lbl))
        if lbl:
            buckets.setdefault(lbl, []).append(w)

    series_rows: List[Dict[str, Any]] = []
    real_series_names = set()
    non_series_works: List[Dict[str, Any]] = []

    for lbl, grp in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), -_median_int([x["digg_count"] for x in kv[1]]))):
        if len(grp) < 2:
            continue
        real_series_names.add(lbl)
        diggs = [x["digg_count"] for x in grp]
        collects = [x["collect_count"] for x in grp]
        clrs = [safe_ratio(x["collect_count"], x["digg_count"]) for x in grp if x["digg_count"] > 0]
        series_rows.append(
            {
                "series": lbl,
                "count": len(grp),
                "median_digg": _median_int(diggs),
                "median_collect": _median_int(collects),
                "median_collect_like_ratio": round(_median_float(clrs), 3),
            }
        )

    for w, lbl in raw_labels:
        if lbl not in real_series_names:
            non_series_works.append(w)

    non_series_median = _median_int([x["digg_count"] for x in non_series_works])
    non_series_clr = round(
        _median_float([safe_ratio(x["collect_count"], x["digg_count"]) for x in non_series_works if x["digg_count"] > 0]),
        3,
    )

    for row in series_rows:
        row["lift_vs_non_series"] = (
            round(row["median_digg"] / non_series_median, 2) if non_series_median > 0 else None
        )

    return {
        "series": series_rows,
        "non_series_count": len(non_series_works),
        "non_series_median_digg": non_series_median,
        "non_series_median_collect_like_ratio": non_series_clr,
    }


def _analyze_title_patterns(works: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Match title hook patterns strictly against title text so sample_title always matches."""
    top_works = sorted(works, key=lambda w: -w["digg_count"])[:10]
    counts: List[Dict[str, Any]] = []
    for label, pat in TITLE_PATTERNS:
        hits = [w["title"] for w in top_works if pat.search(w["title"])]
        if hits:
            counts.append({"pattern": label, "hits": len(hits), "sample_title": clean_one_line(hits[0], 46)})
    counts.sort(key=lambda x: -x["hits"])
    return counts


def _analyze_cadence(works: List[Dict[str, Any]]) -> Dict[str, Any]:
    times = sorted((int(w.get("create_time") or 0) for w in works if int(w.get("create_time") or 0) > 0), reverse=True)
    if len(times) < 2:
        return {"median_gap_days": None, "date_span_days": 0, "sample_count_with_time": len(times)}
    gaps = [(times[i] - times[i + 1]) / 86400.0 for i in range(len(times) - 1) if times[i] > times[i + 1]]
    span = round((times[0] - times[-1]) / 86400.0, 1)
    return {
        "median_gap_days": round(statistics.median(gaps), 1) if gaps else None,
        "date_span_days": span,
        "sample_count_with_time": len(times),
    }


def _render_account_brief(rep: Dict[str, Any]) -> str:
    prof = rep["target_profile"]
    ser = rep["series_analysis"]
    med = rep["engagement_medians"]
    lines = [
        f"# 同行对标模仿蓝图（结构借鉴 · 严禁抄袭）：{prof['nickname']}",
        "",
        f"- **采样口径**：官方 CLI 公开高赞样本（{rep['sample_count']} 条，非对方主页全量作品）",
        f"- **核心互动特征**：藏赞比中位数 `{format_pct(med['collect_like_ratio'])}` / 转赞比 `{format_pct(med['share_like_ratio'])}` / 评赞比 `{format_pct(med['comment_like_ratio'])}`",
        "",
        "## 一、核心起量引擎（系列 vs 非系列）",
        "",
    ]
    if ser["series"]:
        top_s = ser["series"][0]
        lift = f"（是非系列赞中位数的 **{top_s['lift_vs_non_series']}x**）" if top_s.get("lift_vs_non_series") else ""
        lines.append(
            f"- 头部栏目标签：`{top_s['series']}`（样本 {top_s['count']} 条，点赞中位数 {format_num(top_s['median_digg'])} {lift}）"
        )
    else:
        lines.append("- 未检测到明显统一栏目系列，属于单点选题驱动型账号。")
    lines.extend(["", "## 二、最可迁移的标题结构", ""])
    for tp in rep["title_patterns"][:3]:
        lines.append(f"- **{tp['pattern']}**（头部命中 {tp['hits']} 次，示例：{tp['sample_title']}）")
    lines.extend(["", "## 三、你可以立刻落地的一个差异化动作", ""])
    for act in rep["actionable_takeaways"]:
        lines.append(f"- {act}")
    return "\n".join(lines)


def run_account_radar(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=getattr(args, "anonymize", False))
    raw_query = (getattr(args, "account", "") or "").strip()
    hint = (getattr(args, "hint", "") or "").strip()
    use_cache = not getattr(args, "no_cache", False)

    if not args.demo:
        _validate_account_query(raw_query)

    warnings: List[str] = []
    if args.demo:
        demo = load_demo_data().get("peer_account_demo") or {}
        query = raw_query or str(demo.get("query") or "山间效率局")
        candidates = list(demo.get("candidates") or [])
        works = [normalize_pack_item(x) for x in (demo.get("works") or [])]
    else:
        query = raw_query
        candidates = _search_user_candidates_live(query, use_cache=use_cache)
        works = _search_account_works_live(query, pages=getattr(args, "pages", 3), hint=hint, use_cache=use_cache)

    target_cand = _pick_target_candidate(candidates, query, hint=hint)

    if len(candidates) > 1:
        hint_tip = f"（已结合领域词 `{hint}` 优先消歧）" if hint else "（如重名干扰多，可追加 `--hint <领域词>` 精准拉升样本量）"
        warnings.append(
            f"检测到 {len(candidates)} 个同名或相似昵称账号；已按作品 `OpenUserId` 多数票聚焦主号{hint_tip}，请核对下方候选粉丝数确认目标无误。"
        )

    followers = target_cand.get("follower_count")
    diggs = [w["digg_count"] for w in works]
    clrs = [safe_ratio(w["collect_count"], w["digg_count"]) for w in works if w["digg_count"] > 0]
    cmrs = [safe_ratio(w["comment_count"], w["digg_count"]) for w in works if w["digg_count"] > 0]
    shrs = [safe_ratio(w["share_count"], w["digg_count"]) for w in works if w["digg_count"] > 0]
    lfrs = [safe_ratio(w["digg_count"], followers) for w in works] if isinstance(followers, int) and followers > 0 else []

    medians = {
        "digg_count": _median_int(diggs),
        "like_fan_ratio": round(_median_float(lfrs), 2) if lfrs else None,
        "collect_like_ratio": round(_median_float(clrs), 3),
        "comment_like_ratio": round(_median_float(cmrs), 3),
        "share_like_ratio": round(_median_float(shrs), 3),
    }

    series_analysis = _analyze_series(works)
    title_patterns = _analyze_title_patterns(works)
    cadence = _analyze_cadence(works)

    takeaways: List[str] = []
    if series_analysis["series"]:
        top_s = series_analysis["series"][0]
        if top_s.get("lift_vs_non_series") and top_s["lift_vs_non_series"] >= 1.5:
            takeaways.append(
                f"核心打法是「固定栏目化」：其 `{top_s['series']}` 系列赞中位数是非系列的 {top_s['lift_vs_non_series']} 倍；你也应把零散选题收口成 1–2 个连续编号栏目。"
            )
    if medians["collect_like_ratio"] >= 0.35:
        takeaways.append(
            f"高实用资料盘（藏赞比中位数 {format_pct(medians['collect_like_ratio'])}）：观众习惯「先存后用」，借鉴时必须给出清晰步骤、工具清单或模板截图。"
        )
    if medians["share_like_ratio"] >= 0.18:
        takeaways.append(
            f"强社交转发盘（转赞比中位数 {format_pct(medians['share_like_ratio'])}）：内容具备“转给同事/朋友看”的社交货币价值，适合强化反常识对比与行业真话。"
        )
    if title_patterns:
        takeaways.append(
            f"标题首选套路：`{title_patterns[0]['pattern']}`（头部命中 {title_patterns[0]['hits']} 次），复刻结构句式但必须替换为你自己的真实一手案例。"
        )
    if not takeaways:
        takeaways.append("样本量较少或分布较分散，建议追加 `--hint <领域词>` 扩充样本，或挑 1 条作品跑 `dy.py autopsy` 深拆。")

    top_works_out = []
    for w in sorted(works, key=lambda x: -x["digg_count"])[:10]:
        top_works_out.append(
            {
                "video_id": w["video_id"],
                "create_time": int(w.get("create_time") or 0),
                "published_at": format_ts(w["create_time"], "%Y-%m-%d"),
                "title": clean_one_line(w["title"], 52),
                "digg_count": w["digg_count"],
                "collect_count": w["collect_count"],
                "comment_count": w["comment_count"],
                "share_count": w["share_count"],
                "collect_like_ratio": round(safe_ratio(w["collect_count"], w["digg_count"]), 3),
                "url": w["share_url"],
            }
        )

    cands_out = [
        {
            "nickname": anonymizer.author(c["nickname"]),
            "follower_count": c.get("follower_count"),
            "signature": "" if anonymizer.enabled else c.get("signature", ""),
        }
        for c in candidates[:5]
    ]

    rep: Dict[str, Any] = {
        "mode": "demo" if args.demo else "live",
        "query": anonymizer.author(query) if anonymizer.enabled else query,
        "hint": hint,
        "target_profile": {
            "nickname": anonymizer.author(target_cand["nickname"]),
            "follower_count": followers,
            "signature": "" if anonymizer.enabled else target_cand.get("signature", ""),
        },
        "profile_candidates": cands_out,
        "warnings": warnings,
        "sample_boundary": "纯官方 CLI 公开高赞搜索样本（非对方主页全量作品，中位数口径为高赞样本中位数）",
        "sample_count": len(works),
        "engagement_medians": medians,
        "series_analysis": series_analysis,
        "title_patterns": title_patterns,
        "cadence": cadence,
        "actionable_takeaways": takeaways,
        "top_works": top_works_out,
    }

    if getattr(args, "export_brief", ""):
        bp = Path(args.export_brief).expanduser()
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(_render_account_brief(rep) + "\n", encoding="utf-8")
        rep["brief_exported"] = str(bp)

    return rep


# ---------------------------------------------------------------------------
# Peer Account Watchlist & Cross-Day Delta Monitor (state_dir, zero git dirt)
# ---------------------------------------------------------------------------

def _watchlist_path() -> Path:
    return state_dir() / "peer_watchlist.json"


def _snapshots_path() -> Path:
    return state_dir() / "peer_snapshots.json"


def _load_peer_watchlist() -> List[Dict[str, Any]]:
    p = _watchlist_path()
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("accounts"), list):
            return [x for x in raw["accounts"] if isinstance(x, dict) and x.get("account")]
    except (OSError, ValueError):
        pass
    return []


def _save_peer_watchlist(accounts: List[Dict[str, Any]]) -> Path:
    p = _watchlist_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "accounts": accounts,
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def _load_peer_snapshots() -> Dict[str, Any]:
    p = _snapshots_path()
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except (OSError, ValueError):
        pass
    return {}


def _save_peer_snapshots(snaps: Dict[str, Any]) -> None:
    p = _snapshots_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(snaps, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def run_watch_add(args: argparse.Namespace) -> Dict[str, Any]:
    acc = (args.account or "").strip()
    _validate_account_query(acc)
    hint = (args.hint or "").strip()
    category = (args.category or "同行对标").strip()
    note = (args.note or "").strip()

    accounts = _load_peer_watchlist()
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    updated = False
    for item in accounts:
        if item["account"] == acc:
            item["hint"] = hint or item.get("hint", "")
            item["category"] = category
            item["note"] = note or item.get("note", "")
            item["updated_at"] = now_iso
            updated = True
            break
    if not updated:
        accounts.append(
            {
                "account": acc,
                "hint": hint,
                "category": category,
                "note": note,
                "added_at": now_iso,
                "updated_at": now_iso,
            }
        )
    path = _save_peer_watchlist(accounts)
    return {
        "action": "watch-add",
        "updated": updated,
        "account": acc,
        "hint": hint,
        "category": category,
        "note": note,
        "total_watched": len(accounts),
        "watchlist_path": str(path),
    }


def run_watch_remove(args: argparse.Namespace) -> Dict[str, Any]:
    acc = (args.account or "").strip()
    if not acc:
        raise DouyinCLIError("Missing --account <昵称> to remove from peer watchlist.")
    accounts = _load_peer_watchlist()
    kept = [x for x in accounts if x["account"] != acc]
    removed = len(kept) != len(accounts)
    path = _save_peer_watchlist(kept)
    return {
        "action": "watch-remove",
        "account": acc,
        "removed": removed,
        "total_watched": len(kept),
        "watchlist_path": str(path),
    }


def run_watch_list(_args: argparse.Namespace) -> Dict[str, Any]:
    accounts = _load_peer_watchlist()
    snaps = _load_peer_snapshots()
    rows = []
    for item in accounts:
        acc = item["account"]
        snap = snaps.get(acc) if isinstance(snaps.get(acc), dict) else {}
        rows.append(
            {
                "account": acc,
                "hint": item.get("hint", ""),
                "category": item.get("category", "同行对标"),
                "note": item.get("note", ""),
                "last_scanned_at": snap.get("scanned_at", "-"),
                "tracked_videos": len(snap.get("videos") or {}),
            }
        )
    return {
        "action": "watch-list",
        "total_watched": len(rows),
        "watchlist_path": str(_watchlist_path()),
        "accounts": rows,
    }


def run_watch_scan(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=getattr(args, "anonymize", False))
    days = max(1, int(getattr(args, "days", 7) or 7))
    pages = max(1, min(4, int(getattr(args, "pages", 2) or 2)))
    use_cache = not getattr(args, "no_cache", False)
    now_sec = int(time.time())
    cutoff_sec = now_sec - days * 86400

    if args.demo:
        demo = load_demo_data()
        peer_demo = demo.get("peer_account_demo") or {}
        demo_works = [normalize_pack_item(x) for x in (peer_demo.get("works") or [])]
        # Make top 2 demo works look fresh within `--days` window so delta highlights show cleanly
        for idx, w in enumerate(demo_works[:2]):
            w["create_time"] = now_sec - (idx + 1) * 86400
        watched = [
            {"account": str(peer_demo.get("query") or "山间效率局"), "hint": "命令行 效率", "category": "AI效率", "note": "演示对标号"}
        ]
        prev_snaps: Dict[str, Any] = {
            watched[0]["account"]: {
                "scanned_at": format_ts(now_sec - 2 * 86400),
                "videos": {
                    demo_works[1]["video_id"]: {
                        "digg": max(0, demo_works[1]["digg_count"] - max(860, int(demo_works[1]["digg_count"] * 0.25))),
                        "collect": demo_works[1]["collect_count"],
                    }
                }
                if len(demo_works) > 1
                else {},
            }
        }
        demo_works_map = {watched[0]["account"]: (peer_demo.get("candidates") or [], demo_works)}
    else:
        watched = _load_peer_watchlist()
        if not watched:
            raise DouyinCLIError(
                "对标监控列表为空。请先添加对标账号，例如：\n"
                "  python3 scripts/dy.py account watch-add --account '博主昵称' --hint '领域词'\n"
                "或运行 `python3 scripts/dy.py account watch-scan --demo` 体验离线监控报告。"
            )
        prev_snaps = _load_peer_snapshots()
        demo_works_map = {}

    alerts: List[Dict[str, Any]] = []
    peer_summaries: List[Dict[str, Any]] = []
    new_snaps = dict(prev_snaps)

    for entry in watched:
        acc = entry["account"]
        hint = entry.get("hint", "")
        category = entry.get("category", "同行对标")

        if args.demo:
            cands, works = demo_works_map[acc]
        else:
            cands = _search_user_candidates_live(acc, use_cache=use_cache)
            # Use publish_time=0 to also track older works surging in likes, then tag recent ones by create_time
            works = _search_account_works_live(acc, pages=pages, hint=hint, publish_time=0, use_cache=use_cache)

        target_cand = _pick_target_candidate(cands, acc, hint=hint)
        followers = target_cand.get("follower_count")
        prev_peer = prev_snaps.get(acc) if isinstance(prev_snaps.get(acc), dict) else {}
        prev_vids = prev_peer.get("videos") if isinstance(prev_peer.get("videos"), dict) else {}

        new_count = 0
        surging_count = 0
        recent_count = 0
        cur_vid_map: Dict[str, Dict[str, int]] = {}

        for w in works:
            vid = w["video_id"]
            if not vid:
                continue
            digg = w["digg_count"]
            collect = w["collect_count"]
            cur_vid_map[vid] = {"digg": digg, "collect": collect}

            is_recent = bool(w["create_time"] and w["create_time"] >= cutoff_sec)
            if is_recent:
                recent_count += 1

            prev_stat = prev_vids.get(vid)
            tag = ""
            digg_delta: Optional[int] = None
            if prev_stat is None:
                if is_recent or not prev_vids:
                    tag = "NEW"
                    new_count += 1
            else:
                digg_delta = digg - int(prev_stat.get("digg", 0))
                if digg_delta >= max(80, int(digg * 0.12)):
                    tag = f"SURGING +{format_num(digg_delta)}"
                    surging_count += 1

            if tag:
                alerts.append(
                    {
                        "tag": tag,
                        "account": anonymizer.author(acc),
                        "category": category,
                        "followers": followers,
                        "video_id": vid,
                        "published_at": format_ts(w["create_time"], "%Y-%m-%d"),
                        "is_recent": is_recent,
                        "title": clean_one_line(w["title"], 52),
                        "digg_count": digg,
                        "digg_delta": digg_delta,
                        "collect_count": collect,
                        "collect_like_ratio": round(safe_ratio(collect, digg), 3),
                        "like_fan_ratio": round(safe_ratio(digg, followers), 2)
                        if isinstance(followers, int) and followers > 0
                        else None,
                        "url": w["share_url"],
                    }
                )

        peer_summaries.append(
            {
                "account": anonymizer.author(acc),
                "hint": hint,
                "category": category,
                "followers": followers,
                "sampled_works": len(works),
                "recent_works": recent_count,
                "new_hits": new_count,
                "surging_hits": surging_count,
                "had_baseline": bool(prev_vids),
            }
        )

        new_snaps[acc] = {
            "scanned_at": dt.datetime.now().isoformat(timespec="seconds"),
            "followers": followers,
            "videos": {**prev_vids, **cur_vid_map},
        }

    if not args.demo:
        _save_peer_snapshots(new_snaps)

    alerts.sort(key=lambda a: (0 if a["tag"].startswith("SURGING") else 1, -int(a["digg_delta"] or a["digg_count"])))

    rep: Dict[str, Any] = {
        "action": "watch-scan",
        "mode": "demo" if args.demo else "live",
        "window_days": days,
        "watched_count": len(watched),
        "alerts_count": len(alerts),
        "sample_boundary": "基于官方 CLI 公开搜索样本的跨日增量监控（非对方主页全量轮询）",
        "peers": peer_summaries,
        "alerts": alerts[:25],
    }

    if getattr(args, "export_brief", ""):
        bp = Path(args.export_brief).expanduser()
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(render_watch_scan_markdown(rep) + "\n", encoding="utf-8")
        rep["brief_exported"] = str(bp)

    return rep


def render_watch_action_markdown(rep: Dict[str, Any]) -> str:
    act = rep.get("action")
    if act == "watch-add":
        verb = "已更新" if rep.get("updated") else "已加入"
        hint_s = f"（领域词：`{rep['hint']}`）" if rep.get("hint") else ""
        return (
            f"{verb}对标监控账号：**{rep['account']}**{hint_s} | 分类：`{rep['category']}`\n"
            f"- 当前监控池总数：**{rep['total_watched']}** 个（配置文件：`{rep['watchlist_path']}`）\n"
            f"- 立刻跑一次全池扫描：`python3 scripts/dy.py account watch-scan`"
        )
    if act == "watch-remove":
        if rep.get("removed"):
            return f"已从对标监控列表移除：**{rep['account']}**（剩余 {rep['total_watched']} 个）。"
        return f"未在对标监控列表中找到：`{rep['account']}`（当前共 {rep['total_watched']} 个）。"
    if act == "watch-list":
        lines = [
            f"# 对标账号监控池（共 {rep['total_watched']} 个）",
            "",
            f"- 本地真源：`{rep['watchlist_path']}`",
            "",
        ]
        if not rep["accounts"]:
            lines.append("当前列表为空。运行 `python3 scripts/dy.py account watch-add --account '<昵称>' --hint '<领域词>'` 添加。")
            return "\n".join(lines)
        lines.extend(
            [
                "| 账号昵称 | 领域消歧词 (`--hint`) | 分类 | 备注 | 已建档作品数 | 上次扫描 |",
                "| :--- | :--- | :--- | :--- | ---: | :--- |",
            ]
        )
        for row in rep["accounts"]:
            lines.append(
                f"| {row['account']} | {row['hint'] or '-'} | {row['category']} | {row['note'] or '-'} | {row['tracked_videos']} | {row['last_scanned_at']} |"
            )
        return "\n".join(lines)
    return render_watch_scan_markdown(rep)


def render_watch_scan_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [
        f"# 对标账号池跨日增量监控日报 {mode_tag}",
        "",
        f"- 监控账号：**{rep['watched_count']}** 个 | 近 **{rep['window_days']}** 天窗口 | 异动/上新条目：**{rep['alerts_count']}** 条",
        f"- 采样口径：{rep['sample_boundary']}",
    ]
    if rep.get("brief_exported"):
        lines.append(f"- 已保存日报：`{rep['brief_exported']}`")

    lines.extend(
        [
            "",
            "## 一、监控池扫描总览",
            "",
            "| 对标账号 | 分类 | 粉丝 | 命中样本 | 近期作品 | 新冒头 `[NEW]` | 二次起量 `[SURGING]` | 基线状态 |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for p in rep["peers"]:
        fc = format_num(p["followers"]) if p["followers"] is not None else "-"
        base_s = "已有基线" if p["had_baseline"] else "首次建档"
        lines.append(
            f"| {p['account']} | {p['category']} | {fc} | {p['sampled_works']} | {p['recent_works']} | {p['new_hits']} | {p['surging_hits']} | {base_s} |"
        )

    lines.extend(["", "## 二、重点异动与上新作品（优先拆解）", ""])
    if not rep["alerts"]:
        lines.append("- 本次扫描暂无新增或显著起量作品；基线已刷新，明日再扫即可捕获增量。")
    else:
        tbl = [
            "| 信号 | 账号 | 发布日期 | 标题 | 赞 | 藏赞比 | 赞粉比 | 原链 |",
            "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
        ]
        for a in rep["alerts"]:
            t = a["title"].replace("|", "/")
            lfr = f"{a['like_fan_ratio']:.2f}x" if a.get("like_fan_ratio") is not None else "-"
            tbl.append(
                f"| `{a['tag']}` | {a['account']} | {a['published_at']} | {t} | {format_num(a['digg_count'])} | "
                f"{format_pct(a['collect_like_ratio'])} | {lfr} | [查看]({a['url']}) |"
            )
        fenced, _ = wrap_untrusted_data("\n".join(tbl), label="untrusted_douyin_peer_watch")
        lines.append(fenced)

    return "\n".join(lines)


def render_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    prof = rep["target_profile"]
    med = rep["engagement_medians"]
    ser = rep["series_analysis"]
    cad = rep["cadence"]

    fan_str = format_num(prof["follower_count"]) if prof["follower_count"] is not None else "未查到"
    lfr_str = f"{med['like_fan_ratio']:.2f}x" if med["like_fan_ratio"] is not None else "-"
    lines = [
        f"# 同行对标账号深度运营拆解：{prof['nickname']} {mode_tag}",
        "",
        f"- **目标账号**：{prof['nickname']}（粉丝：{fan_str}）" + (f" — {prof['signature']}" if prof["signature"] else ""),
        f"- **采样口径**：{rep['sample_boundary']}（共命中 **{rep['sample_count']}** 条）",
    ]
    if rep.get("hint"):
        lines.append(f"- **领域消歧词**：`{rep['hint']}`")
    if rep.get("brief_exported"):
        lines.append(f"- **已导出对标模仿蓝图**：`{rep['brief_exported']}`")
    if rep["warnings"]:
        lines.append("")
        for w in rep["warnings"]:
            lines.append(f"> [WARN] {w}")

    if len(rep["profile_candidates"]) > 1:
        lines.extend(["", "### 同名/相似候选核对", ""])
        for c in rep["profile_candidates"]:
            fc = format_num(c["follower_count"]) if c["follower_count"] is not None else "未知"
            sig = f" | {c['signature']}" if c["signature"] else ""
            lines.append(f"- {c['nickname']}（粉丝 {fc}{sig}）")

    lines.extend(
        [
            "",
            "## 一、四维互动结构中位数（高赞样本）",
            "",
            "| 点赞中位数 | 赞粉比中位数 | 藏赞比中位数 | 转赞比中位数 | 评赞比中位数 | 发布间隔中位数 |",
            "| ---: | ---: | ---: | ---: | ---: | ---: |",
            f"| {format_num(med['digg_count'])} | {lfr_str} | {format_pct(med['collect_like_ratio'])} | "
            f"{format_pct(med['share_like_ratio'])} | {format_pct(med['comment_like_ratio'])} | "
            f"{str(cad['median_gap_days']) + ' 天' if cad['median_gap_days'] is not None else '-'} |",
            "",
            "## 二、他到底靠什么起量？（系列 vs 非系列对比）",
            "",
        ]
    )

    if ser["series"]:
        lines.append("| 栏目/系列标签 | 样本数 | 点赞中位数 | 收藏中位数 | 藏赞比中位数 | 相对非系列倍率 |")
        lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
        for row in ser["series"]:
            lift = f"{row['lift_vs_non_series']:.2f}x" if row.get("lift_vs_non_series") else "-"
            lines.append(
                f"| `{row['series']}` | {row['count']} | {format_num(row['median_digg'])} | "
                f"{format_num(row['median_collect'])} | {format_pct(row['median_collect_like_ratio'])} | **{lift}** |"
            )
        lines.append(
            f"| *散装/非系列内容* | {ser['non_series_count']} | {format_num(ser['non_series_median_digg'])} | - | {format_pct(ser['non_series_median_collect_like_ratio'])} | 1.00x |"
        )
    else:
        lines.append("- 未检测到明显统一系列标签，账号以单点选题爆发为主。")

    lines.extend(["", "## 三、头部标题句式套路", ""])
    if rep["title_patterns"]:
        for tp in rep["title_patterns"]:
            lines.append(f"- **{tp['pattern']}**（命中 {tp['hits']} 次）— 示例：{tp['sample_title']}")
    else:
        lines.append("- 暂无明显高频句式模板。")

    lines.extend(["", "## 四、可立刻借鉴的 3 条落地动作", ""])
    for act in rep["actionable_takeaways"]:
        lines.append(f"- {act}")

    if rep["top_works"]:
        lines.extend(["", "## 五、高赞样本明细（可挑 1 条跑 `dy.py autopsy` 深拆）", ""])
        tbl = [
            "| 发布日期 | 标题 | 点赞 | 收藏 | 评论 | 转发 | 藏赞比 | 原链 |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
        for w in rep["top_works"]:
            t = w["title"].replace("|", "/")
            tbl.append(
                f"| {w['published_at']} | {t} | {format_num(w['digg_count'])} | {format_num(w['collect_count'])} | "
                f"{format_num(w['comment_count'])} | {format_num(w['share_count'])} | {format_pct(w['collect_like_ratio'])} | [查看]({w['url']}) |"
            )
        fenced, _ = wrap_untrusted_data("\n".join(tbl), label="untrusted_douyin_account")
        lines.append(fenced)

    return "\n".join(lines)


def main() -> None:
    # Support both direct benchmark flags (`--account ...`) and watchlist subcommands (`watch-add/list/remove/scan`)
    if len(sys.argv) >= 2 and sys.argv[1] in WATCH_SUBCOMMANDS:
        sub_cmd = sys.argv[1]
        sub_argv = sys.argv[2:]
        if sub_cmd == "watch-add":
            p = argparse.ArgumentParser(prog="account_radar.py watch-add", description="Add/update a peer account in watchlist.")
            p.add_argument("--account", required=True, help="Target creator nickname")
            p.add_argument("--hint", default="", help="Optional niche keyword to disambiguate same-name accounts")
            p.add_argument("--category", default="同行对标", help="Category label")
            p.add_argument("--note", default="", help="Optional memo")
            p.add_argument("--json", action="store_true", help="Output raw JSON")
            args = p.parse_args(sub_argv)
            try:
                rep = run_watch_add(args)
                print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_watch_action_markdown(rep))
            except Exception as exc:
                print_error_and_exit(exc)
            return

        if sub_cmd == "watch-remove":
            p = argparse.ArgumentParser(prog="account_radar.py watch-remove", description="Remove a peer account from watchlist.")
            p.add_argument("--account", required=True, help="Target creator nickname to remove")
            p.add_argument("--json", action="store_true", help="Output raw JSON")
            args = p.parse_args(sub_argv)
            try:
                rep = run_watch_remove(args)
                print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_watch_action_markdown(rep))
            except Exception as exc:
                print_error_and_exit(exc)
            return

        if sub_cmd == "watch-list":
            p = argparse.ArgumentParser(prog="account_radar.py watch-list", description="List all watched peer accounts.")
            p.add_argument("--json", action="store_true", help="Output raw JSON")
            args = p.parse_args(sub_argv)
            try:
                rep = run_watch_list(args)
                print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_watch_action_markdown(rep))
            except Exception as exc:
                print_error_and_exit(exc)
            return

        if sub_cmd == "watch-scan":
            p = argparse.ArgumentParser(prog="account_radar.py watch-scan", description="Scan all watched peers for NEW & SURGING works.")
            p.add_argument("--days", type=int, default=7, help="Recent publication window in days (default: 7)")
            p.add_argument("--pages", type=int, default=2, help="Search pages per peer (1-4, default: 2)")
            p.add_argument("--export-brief", default="", help="Optional Markdown report path")
            p.add_argument("--no-cache", action="store_true", help="Bypass 5-minute local TTL cache")
            p.add_argument("--anonymize", action="store_true", help="Anonymize creator nicknames")
            p.add_argument("--json", action="store_true", help="Output raw JSON")
            p.add_argument("--demo", action="store_true", help="Run offline synthetic watchlist scan")
            args = p.parse_args(sub_argv)
            try:
                rep = run_watch_scan(args)
                print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_watch_scan_markdown(rep))
            except Exception as exc:
                print_error_and_exit(exc)
            return

    parser = argparse.ArgumentParser(
        description=(
            "Combo 8: Peer creator account deep operations benchmark & persistent Watchlist Monitor.\n"
            "Subcommands: watch-add | watch-list | watch-remove | watch-scan"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--account", default="", help="Target creator nickname (official CLI does not accept sec_uid URLs)")
    parser.add_argument("--hint", default="", help="Optional niche keyword (e.g. 'AI 开源') to disambiguate same-name creators and expand samples")
    parser.add_argument("--pages", type=int, default=3, help="Search pages to scan (1-6, default: 3)")
    parser.add_argument("--export-brief", default="", help="Optional path to export an anti-plagiarism benchmark brief")
    parser.add_argument("--no-cache", action="store_true", help="Bypass 5-minute local TTL cache")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator nickname in exported report")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run with offline synthetic peer demo data")
    args = parser.parse_args()

    try:
        rep = run_account_radar(args)
        print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
