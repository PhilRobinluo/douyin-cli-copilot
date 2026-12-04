#!/usr/bin/env python3
"""Combo 8: Peer creator account deep operations benchmark (pure official CLI, stdlib only).

BOUNDARY TRANSPARENCY:
- Official `douyin-open-cli` has NO command to list another user's full profile timeline or query by `sec_uid`.
- This module strictly stays within official CLI read-only APIs (`search users` + `search all` + `video get`),
  clusters the real target via `OpenUserId` majority vote, flags same-name ambiguity instead of guessing,
  and explicitly labels metrics as "high-engagement search sample" rather than full-timeline totals.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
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
    run_cli,
    safe_ratio,
    unwrap_response,
    wrap_untrusted_data,
)

TITLE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("系列栏目型（【…】/第N期）", re.compile(r"(【[^】]{2,16}】|第\s*\d+\s*[期集课]|EP\s*\d+|#\S+实战)", re.IGNORECASE)),
    ("数字清单型（3个/5步/30秒）", re.compile(r"(\d+\s*[个步条种套招秒分钟小时天招]|Top\s*\d+)", re.IGNORECASE)),
    ("痛点反问/揭秘型（为什么/怎么）", re.compile(r"(为什么|为啥|怎么|如何|到底|凭什么|[?？])")),
    ("避坑警示/反常识型（别再/误区）", re.compile(r"(别再|不要再|避坑|误区|翻车|踩坑|真话|真相|不吹不黑|千万别)")),
    ("对比/实测验证型（对比/实测）", re.compile(r"(实测|对比|评测|拆解|复盘|亲测|零基础|手把手)")),
]


def _median_int(values: List[int]) -> int:
    if not values:
        return 0
    return int(round(statistics.median(values)))


def _median_float(values: List[float]) -> float:
    if not values:
        return 0.0
    return float(statistics.median(values))


def _search_user_candidates_live(nickname: str) -> List[Dict[str, Any]]:
    payload = run_cli(["search", "users", "--keyword", nickname, "--count", "8"], timeout=25, retry_readonly=True)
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


def _search_account_works_live(nickname: str, pages: int = 3) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    seen = set()
    cursor = 0
    search_id = ""

    for _ in range(max(1, min(6, pages))):
        args = [
            "search",
            "all",
            "--keyword",
            nickname,
            "--count",
            "20",
            "--publish-time",
            "0",
            "--sort-type",
            "0",
        ]
        if cursor > 0:
            args.extend(["--cursor", str(cursor)])
        if search_id:
            args.extend(["--search-id", search_id])
        payload = run_cli(args, timeout=30, retry_readonly=True)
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

    if not collected:
        return []

    # Filter search hits whose author matches target nickname (exact first, then substring)
    exact_hits = [x for x in collected if x["author_name"] == nickname]
    candidates = exact_hits if exact_hits else [x for x in collected if nickname.lower() in x["author_name"].lower()]
    if not candidates:
        return []

    pack_map = fetch_video_pack_batch([x["video_id"] for x in candidates[:40]])
    packs = [pack_map[x["video_id"]] for x in candidates if x["video_id"] in pack_map]
    if not packs:
        return candidates

    # Majority-vote by OpenUserId to separate same-name accounts cleanly
    oid_counts: Dict[str, int] = {}
    for p in packs:
        oid = p.get("author_open_id") or ""
        if oid:
            oid_counts[oid] = oid_counts.get(oid, 0) + 1
    if oid_counts:
        dominant_oid = max(oid_counts.items(), key=lambda kv: kv[1])[0]
        filtered = [p for p in packs if not p.get("author_open_id") or p.get("author_open_id") == dominant_oid]
        if filtered:
            return filtered
    return packs


def _extract_series_label(title: str, desc: str) -> str:
    combined = f"{title} {desc}"
    # 1. Explicit bracket series marker e.g. 【命令行实战01】 -> 命令行实战
    m = re.search(r"【([\u4e00-\u9fffA-Za-z0-9_\-]{2,12}?)(?:\s*\d+)?】", combined)
    if m:
        return m.group(1).strip()
    # 2. Explicit #hashtag candidates (excluding ultra-generic tags)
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

    # Only treat labels with >= 2 works as real recurring series
    real_series_names = {k for k, v in buckets.items() if len(v) >= 2}
    series_rows: List[Dict[str, Any]] = []
    non_series_works: List[Dict[str, Any]] = []

    for name in sorted(real_series_names, key=lambda k: -_median_int([x["digg_count"] for x in buckets[k]])):
        items = buckets[name]
        diggs = [x["digg_count"] for x in items]
        collects = [x["collect_count"] for x in items]
        clrs = [safe_ratio(x["collect_count"], x["digg_count"]) for x in items if x["digg_count"] > 0]
        series_rows.append(
            {
                "series": name,
                "count": len(items),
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
    top_works = sorted(works, key=lambda w: -w["digg_count"])[:10]
    counts: List[Dict[str, Any]] = []
    for label, pat in TITLE_PATTERNS:
        hits = [w["title"] for w in top_works if pat.search(f"{w['title']} {w['desc']}")]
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
    anonymizer = Anonymizer(enabled=args.anonymize)
    raw_query = (args.account or "").strip()

    if not args.demo:
        if not raw_query:
            raise DouyinCLIError("Missing --account <昵称>. Example: --account '某创作者昵称' (or pass --demo).")
        if "v.douyin.com" in raw_query or "douyin.com/user/" in raw_query or "MS4wLjABAAAA" in raw_query:
            raise DouyinCLIError(
                "官方 CLI 边界说明：`douyin-open-cli search users` 不支持主页链接或 `sec_uid` 查询（会报 invalid keyword）。"
                "请直接传入该博主的准确昵称，例如：`python3 scripts/dy.py account --account '<博主昵称>'`。"
            )

    warnings: List[str] = []
    if args.demo:
        demo = load_demo_data().get("peer_account_demo") or {}
        query = raw_query or str(demo.get("query") or "山间效率局")
        candidates = list(demo.get("candidates") or [])
        works = [normalize_pack_item(x) for x in (demo.get("works") or [])]
    else:
        query = raw_query
        candidates = _search_user_candidates_live(query)
        works = _search_account_works_live(query, pages=args.pages)

    exact_cands = [c for c in candidates if c["nickname"] == query]
    target_cand = exact_cands[0] if exact_cands else (candidates[0] if candidates else {"nickname": query, "follower_count": None, "signature": ""})

    if len(candidates) > 1:
        warnings.append(
            f"检测到 {len(candidates)} 个同名或相似昵称账号；已按作品 `OpenUserId` 多数票聚焦主号，请核对下方候选粉丝数确认目标无误。"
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
        takeaways.append("样本量较少或分布较分散，建议对头部单条作品运行 `dy.py autopsy` 深拆口播结构与评论区追问。")

    top_works_out = []
    for w in sorted(works, key=lambda x: -x["digg_count"])[:10]:
        top_works_out.append(
            {
                "video_id": w["video_id"],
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
    parser = argparse.ArgumentParser(
        description="Combo 8: Peer creator account deep operations benchmark (pure official CLI, stdlib only)."
    )
    parser.add_argument("--account", default="", help="Target creator nickname (official CLI does not accept sec_uid URLs)")
    parser.add_argument("--pages", type=int, default=3, help="Search pages to scan (1-6, default: 3)")
    parser.add_argument("--export-brief", default="", help="Optional path to export an anti-plagiarism benchmark brief")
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
