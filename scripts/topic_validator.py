#!/usr/bin/env python3
"""Combo 9: Topic Search-Result Low-Follower Viral Gatekeeper (Go / Caution / No-Go).

Core creator rule ("搜索结果低粉爆款验证法"):
- Before spending hours writing/filming a new topic, check Douyin search results via official
  `douyin-open-cli` (`search all` / `search image-text` + `video get` + `search users`):
  1. Proven recent low-follower viral hits found -> GO (worth filming; inspect angle & hooks).
  2. Only big accounts or weak emerging signal -> CAUTION (narrow angle or light-test first).
  3. Zero recent low-follower viral hits -> NO-GO (drop/defer; save 4 hours of wasted work).
- Supports single-topic deep validation (`--topic`) and multi-topic batch tournament (`--topics "A,B,C"`).
- Pure Python 3.9+ stdlib, zero pip dependencies, strict official CLI boundaries.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dy_common import (
    Anonymizer,
    DouyinCLIError,
    clean_one_line,
    fetch_video_pack_batch,
    fetch_video_text_detail,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    lookup_author_followers,
    normalize_image_text_item,
    normalize_pack_item,
    normalize_search_item,
    parallel_map,
    print_error_and_exit,
    run_cli_cached,
    safe_ratio,
    unwrap_response,
    wrap_untrusted_data,
)


def _publish_time_bucket(recent_days: int) -> int:
    if recent_days <= 1:
        return 1
    if recent_days <= 7:
        return 7
    return 180


def _search_topic_candidates_live(
    topic: str,
    recent_days: int,
    count: int,
    media_type: str,
    use_cache: bool,
) -> List[Dict[str, Any]]:
    pub_bucket = _publish_time_bucket(recent_days)
    collected: List[Dict[str, Any]] = []
    seen = set()

    def _absorb(items: List[Dict[str, Any]]) -> None:
        for item in items:
            vid = item["video_id"]
            if vid and vid not in seen:
                seen.add(vid)
                collected.append(item)

    if media_type in ("video", "both"):
        # Combine likes-sorted and relevance-sorted search within the window for balanced coverage
        for sort_type in (1, 0):
            try:
                payload = run_cli_cached(
                    "topic_search_video",
                    [
                        "search",
                        "all",
                        "--keyword",
                        topic,
                        "--publish-time",
                        str(pub_bucket),
                        "--sort-type",
                        str(sort_type),
                        "--count",
                        str(min(20, max(5, count))),
                    ],
                    ttl_sec=300,
                    use_cache=use_cache,
                    timeout=30,
                )
                data, _ = unwrap_response(payload)
                parsed = [normalize_search_item(x) for x in (data.get("result") or [])]
                _absorb([x for x in parsed if x is not None])
            except DouyinCLIError:
                if sort_type == 1:
                    raise
            if len(collected) >= count:
                break

    if media_type in ("image-text", "both"):
        try:
            payload = run_cli_cached(
                "topic_search_img",
                [
                    "search",
                    "image-text",
                    "--keyword",
                    topic,
                    "--publish-time",
                    str(pub_bucket),
                    "--sort-type",
                    "1",
                    "--count",
                    str(min(15, max(5, count // 2))),
                ],
                ttl_sec=300,
                use_cache=use_cache,
                timeout=30,
            )
            data, _ = unwrap_response(payload)
            parsed = [normalize_image_text_item(x) for x in (data.get("result") or [])]
            _absorb([x for x in parsed if x is not None])
        except DouyinCLIError:
            if media_type == "image-text":
                raise

    if not collected:
        return []

    # Hydrate exact create_time + full 4-metric counts via batch `video get`
    video_ids = [x["video_id"] for x in collected[:count] if x.get("media_type", "video") == "video"]
    pack_map = fetch_video_pack_batch(video_ids) if video_ids else {}

    hydrated: List[Dict[str, Any]] = []
    for item in collected[:count]:
        vid = item["video_id"]
        if vid in pack_map:
            merged = dict(pack_map[vid])
            merged["media_type"] = item.get("media_type", "video")
            hydrated.append(merged)
        else:
            hydrated.append(item)
    return hydrated


def _evaluate_single_topic(
    topic: str,
    recent_days: int,
    max_followers: int,
    min_likes: int,
    min_ratio: float,
    count: int,
    media_type: str,
    with_evidence: bool,
    use_cache: bool,
    demo_mode: bool,
    demo_data: Dict[str, Any],
    anonymizer: Anonymizer,
) -> Dict[str, Any]:
    now_sec = int(time.time())
    cutoff_sec = now_sec - recent_days * 86400

    if demo_mode:
        t_low = topic.lower()
        # Synthetic demo topics cover all 3 verdicts (GO, CAUTION, NO-GO) cleanly
        raw_items = [normalize_pack_item(x) for x in (demo_data.get("topic_validator_demo", {}).get("items") or [])]
        demo_fans = dict(demo_data.get("topic_validator_demo", {}).get("author_followers") or {})
        demo_texts = dict(demo_data.get("video_texts") or {})

        # Adjust timestamps relative to current time so demo never goes stale
        candidates: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw_items):
            cp = dict(item)
            age_days = int(item.get("demo_age_days") or (idx + 2))
            # Pull age_days from raw dict if present
            raw_src = (demo_data.get("topic_validator_demo", {}).get("items") or [])[idx]
            age_days = int(raw_src.get("demo_age_days", idx + 2))
            cp["create_time"] = now_sec - age_days * 86400
            cp["media_type"] = str(raw_src.get("media_type") or "video")
            hay = f"{cp['title']} {cp['desc']}".lower()
            if any(tok in hay for tok in t_low.replace("，", ",").split() if tok):
                candidates.append(cp)

        follower_map = {k: int(v) for k, v in demo_fans.items()}
    else:
        candidates = _search_topic_candidates_live(
            topic=topic,
            recent_days=recent_days,
            count=count,
            media_type=media_type,
            use_cache=use_cache,
        )
        demo_texts = {}
        # Pre-filter to recent window before looking up author followers to minimize CLI calls
        recent_authors = []
        seen_a = set()
        for item in candidates:
            ct = int(item.get("create_time") or 0)
            if ct > 0 and ct < cutoff_sec:
                continue
            aname = item.get("author_name") or ""
            if aname and aname != "未知作者" and aname not in seen_a:
                seen_a.add(aname)
                recent_authors.append(aname)
        fans_list = parallel_map(
            lambda n: lookup_author_followers(n, use_cache=use_cache),
            recent_authors[:15],
            max_workers=4,
        )
        follower_map = dict(zip(recent_authors[:15], fans_list))

    recent_items: List[Dict[str, Any]] = []
    proven_hits: List[Dict[str, Any]] = []
    emerging_signals: List[Dict[str, Any]] = []
    big_account_hits: List[Dict[str, Any]] = []

    for item in candidates:
        ct = int(item.get("create_time") or 0)
        # Strict recency gate: if create_time is known and older than recent_days, exclude from recent hits
        if ct > 0 and ct < cutoff_sec:
            continue

        aname = item.get("author_name") or "未知作者"
        followers = follower_map.get(aname)
        digg = int(item.get("digg_count") or 0)
        collect = int(item.get("collect_count") or 0)
        comment = int(item.get("comment_count") or 0)
        share = int(item.get("share_count") or 0)
        lfr = safe_ratio(digg, followers) if isinstance(followers, int) and followers > 0 else None
        clr = safe_ratio(collect, digg)
        age_days = round(max(0.0, (now_sec - ct) / 86400.0), 1) if ct > 0 else None

        enriched = {
            "video_id": item["video_id"],
            "media_type": item.get("media_type", "video"),
            "published_at": format_ts(ct, "%Y-%m-%d") if ct > 0 else "-",
            "age_days": age_days,
            "title": clean_one_line(item["title"], 56),
            "author": anonymizer.author(aname),
            "followers": followers,
            "digg_count": digg,
            "collect_count": collect,
            "comment_count": comment,
            "share_count": share,
            "like_fan_ratio": round(lfr, 2) if lfr is not None else None,
            "collect_like_ratio": round(clr, 3),
            "url": item["share_url"],
            "tier": "observe",
        }
        recent_items.append(enriched)

        is_low_fan = isinstance(followers, int) and 0 < followers <= max_followers
        if is_low_fan:
            strong_ratio = lfr is not None and lfr >= min_ratio and digg >= min_likes
            strong_volume = digg >= max(2000, min_likes * 2)
            if strong_ratio or strong_volume:
                enriched["tier"] = "proven_low_fan_viral"
                proven_hits.append(enriched)
            elif digg >= max(150, int(min_likes * 0.4)) and (clr >= 0.45 or (lfr is not None and lfr >= min_ratio * 0.6)):
                enriched["tier"] = "emerging_low_fan"
                emerging_signals.append(enriched)
        elif isinstance(followers, int) and followers > max_followers and digg >= min_likes:
            enriched["tier"] = "big_account_only"
            big_account_hits.append(enriched)

    proven_hits.sort(key=lambda x: (-(x["like_fan_ratio"] or 0.0), -x["digg_count"]))
    emerging_signals.sort(key=lambda x: -x["digg_count"])
    big_account_hits.sort(key=lambda x: -x["digg_count"])

    # Traffic-light Go / Caution / No-Go verdict
    top_hit = proven_hits[0] if proven_hits else None
    strong_single = bool(
        top_hit
        and (
            top_hit["digg_count"] >= max(1500, min_likes * 3)
            or (top_hit["like_fan_ratio"] is not None and top_hit["like_fan_ratio"] >= 1.5)
        )
    )

    if len(proven_hits) >= 2 or strong_single:
        verdict = "GO"
        verdict_label = "GO · 建议立项开拍"
        reason = (
            f"近 {recent_days} 天内检出 {len(proven_hits)} 条真实低粉爆款（粉丝 <= {format_num(max_followers)}），"
            f"最高赞粉比 {top_hit['like_fan_ratio']}x（{format_num(top_hit['digg_count'])} 赞 / {format_num(top_hit['followers'])} 粉），"
            "说明该选题在抖音当前流量池具备自然起量需求。"
        )
        next_action = "立刻借鉴下方头部低粉黑马的切角与钩子，替换为你自己的一手案例与实测画面开拍。"
    elif len(proven_hits) == 1 or len(emerging_signals) >= 1:
        verdict = "CAUTION"
        verdict_label = "CAUTION · 苗头偏薄，建议轻测或换切角"
        reason = (
            f"近 {recent_days} 天仅检出 {len(proven_hits)} 条低粉过线作品、{len(emerging_signals)} 条低粉早期收藏苗头，"
            "需求信号还不够厚，不建议直接投入重成本制作。"
        )
        next_action = "可收窄到更具体的痛点词再测一次，或先拍一条 45 秒轻成本口播测反馈。"
    elif len(big_account_hits) >= 2:
        verdict = "CAUTION"
        verdict_label = "CAUTION · 仅大号跑出，低粉暂无突围"
        reason = (
            f"近 {recent_days} 天内有 {len(big_account_hits)} 条大号高赞作品（粉丝 > {format_num(max_followers)}），"
            "但低粉账号 0 条跑出爆款，大概率吃的是大号粉丝底盘而非选题本身自然流量。"
        )
        next_action = "换一个反常识细分切角重新做一次 `topic-check`，避免直接和大号拼同质化大词。"
    else:
        verdict = "NO-GO"
        verdict_label = "NO-GO · 建议放弃 / 暂缓立项"
        reason = (
            f"近 {recent_days} 天内在抖音搜索结果中连 1 条低粉爆款都未检出（已扫描 {len(candidates)} 条样本，近 {recent_days} 天有效 {len(recent_items)} 条）。"
            "按「搜索结果低粉爆款验证法」，没有近期低粉跑通的选题坚决不凭感觉硬拍。"
        )
        next_action = "直接换题或拆成更贴近大众搜索习惯的大白话关键词重测，立省 4 小时沉没成本。"

    # Pull Top 2 transcripts ONLY when GO/CAUTION (NO-GO fails fast with zero wasted calls)
    evidence_transcripts: List[Dict[str, Any]] = []
    if with_evidence and verdict in ("GO", "CAUTION"):
        target_ev = (proven_hits or emerging_signals)[:2]
        if target_ev:
            if demo_mode:
                for w in target_ev:
                    txt = str(demo_texts.get(w["video_id"]) or "")
                    evidence_transcripts.append(
                        {
                            "video_id": w["video_id"],
                            "title": w["title"],
                            "snippet": clean_one_line(txt, 140) if txt else "（示例未附口播文本）",
                        }
                    )
            else:
                def _get_snip(w: Dict[str, Any]) -> Dict[str, Any]:
                    try:
                        td = fetch_video_text_detail(w["video_id"], use_cache=use_cache)
                        snip = clean_one_line(td.get("text") or "", 140) or f"（{td.get('reason') or '无口播文稿'}）"
                    except DouyinCLIError:
                        snip = "（暂未提取到口播文稿）"
                    return {"video_id": w["video_id"], "title": w["title"], "snippet": snip}

                evidence_transcripts = parallel_map(_get_snip, target_ev, max_workers=2)

    return {
        "topic": topic,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "reason": reason,
        "next_action": next_action,
        "thresholds": {
            "recent_days": recent_days,
            "max_followers": max_followers,
            "min_likes": min_likes,
            "min_ratio": min_ratio,
            "media_type": media_type,
        },
        "stats": {
            "scanned_total": len(candidates),
            "recent_items_count": len(recent_items),
            "proven_low_fan_count": len(proven_hits),
            "emerging_low_fan_count": len(emerging_signals),
            "big_account_only_count": len(big_account_hits),
            "peak_like_fan_ratio": top_hit["like_fan_ratio"] if top_hit else None,
            "peak_low_fan_digg": top_hit["digg_count"] if top_hit else 0,
        },
        "proven_low_fan_hits": proven_hits[:8],
        "emerging_signals": emerging_signals[:4],
        "big_account_hits": big_account_hits[:3],
        "evidence_transcripts": evidence_transcripts,
    }


def run_topic_validator(args: argparse.Namespace) -> Dict[str, Any]:
    anonymizer = Anonymizer(enabled=args.anonymize)
    demo_data = load_demo_data() if args.demo else {}

    raw_topics: List[str] = []
    if getattr(args, "topics", ""):
        raw_topics = [t.strip() for t in re.split(r"[,，\n]+", args.topics) if t.strip()]
    elif getattr(args, "topic", ""):
        raw_topics = [args.topic.strip()]

    if args.demo and not raw_topics:
        raw_topics = ["AI工作流", "个人知识库", "量子玄学算命"]
    if not raw_topics:
        raise DouyinCLIError(
            "Missing --topic <选题词> or --topics '选题A,选题B,选题C'.\n"
            "Example: python3 scripts/dy.py topic-check --topic 'Claude写代码' --recent-days 30"
        )
    raw_topics = raw_topics[:5]

    use_cache = not getattr(args, "no_cache", False)
    with_evidence = not getattr(args, "fast", False) and len(raw_topics) <= 2

    results: List[Dict[str, Any]] = []
    for kw in raw_topics:
        res = _evaluate_single_topic(
            topic=kw,
            recent_days=max(1, min(180, int(args.recent_days))),
            max_followers=max(1000, int(args.max_followers)),
            min_likes=max(50, int(args.min_likes)),
            min_ratio=max(0.05, float(args.min_ratio)),
            count=max(5, min(30, int(args.count))),
            media_type=args.media_type,
            with_evidence=with_evidence,
            use_cache=use_cache,
            demo_mode=args.demo,
            demo_data=demo_data,
            anonymizer=anonymizer,
        )
        results.append(res)

    verdict_order = {"GO": 0, "CAUTION": 1, "NO-GO": 2}
    ranked = sorted(
        results,
        key=lambda r: (
            verdict_order.get(r["verdict"], 9),
            -r["stats"]["proven_low_fan_count"],
            -(r["stats"]["peak_like_fan_ratio"] or 0.0),
            -r["stats"]["peak_low_fan_digg"],
        ),
    )

    go_topics = [r["topic"] for r in ranked if r["verdict"] == "GO"]
    nogo_topics = [r["topic"] for r in ranked if r["verdict"] == "NO-GO"]

    rep: Dict[str, Any] = {
        "mode": "demo" if args.demo else "live",
        "method": "抖音搜索结果低粉爆款验证法（有近期低粉爆款就做，连 1 个都没有就不做）",
        "thresholds": {
            "recent_days": args.recent_days,
            "max_followers": args.max_followers,
            "min_likes": args.min_likes,
            "min_ratio": args.min_ratio,
            "media_type": args.media_type,
        },
        "summary": {
            "tested_count": len(ranked),
            "go_count": len(go_topics),
            "caution_count": sum(1 for r in ranked if r["verdict"] == "CAUTION"),
            "nogo_count": len(nogo_topics),
            "recommended_first": go_topics[0] if go_topics else "",
        },
        "results": ranked,
    }

    if getattr(args, "export_brief", ""):
        bp = Path(args.export_brief).expanduser()
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(render_markdown(rep) + "\n", encoding="utf-8")
        rep["brief_exported"] = str(bp)

    return rep


def render_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    th = rep["thresholds"]
    sm = rep["summary"]

    lines = [
        f"# 抖音选题「搜索结果低粉爆款验证法」立项报告 {mode_tag}",
        "",
        f"- **立项铁律**：{rep['method']}",
        f"- **验收门槛**：近 **{th['recent_days']}** 天发布 | 粉丝 <= **{format_num(th['max_followers'])}** | 点赞 >= **{format_num(th['min_likes'])}** & 赞粉比 >= **{th['min_ratio']}x**（赛道：`{th['media_type']}`）",
        f"- **总计判定**：`GO` **{sm['go_count']}** 个 | `CAUTION` **{sm['caution_count']}** 个 | `NO-GO` **{sm['nogo_count']}** 个"
        + (f" | **首选开拍**：`{sm['recommended_first']}`" if sm.get("recommended_first") else " | **当前无明确立项选题，建议换题**"),
    ]
    if rep.get("brief_exported"):
        lines.append(f"- **已导出验证简报**：`{rep['brief_exported']}`")

    # Summary PK Table
    lines.extend(
        [
            "",
            "## 一、立项红绿灯总览",
            "",
            "| 选题关键词 | 判定结论 | 近期低粉爆款 | 早期苗头 | 仅大号高赞 | 最高赞粉比 | 最高低粉赞 | 下一步动作 |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for r in rep["results"]:
        st = r["stats"]
        lfr = f"{st['peak_like_fan_ratio']:.2f}x" if st["peak_like_fan_ratio"] is not None else "-"
        lines.append(
            f"| **{r['topic']}** | `{r['verdict']}` | {st['proven_low_fan_count']} | {st['emerging_low_fan_count']} | "
            f"{st['big_account_only_count']} | {lfr} | {format_num(st['peak_low_fan_digg'])} | {clean_one_line(r['next_action'], 36)} |"
        )

    lines.extend(["", "## 二、逐选题实证拆解", ""])
    for r in rep["results"]:
        lines.append(f"### 选题：{r['topic']} — `{r['verdict_label']}`")
        lines.append("")
        lines.append(f"- **判定依据**：{r['reason']}")
        lines.append(f"- **执行建议**：{r['next_action']}")

        hits = r["proven_low_fan_hits"] or r["emerging_signals"]
        if hits:
            lines.append("")
            tbl = [
                "| 发布日期 | 作者 | 粉丝 | 标题 | 赞 | 藏赞比 | 赞粉比 | 原链 |",
                "| :--- | :--- | ---: | :--- | ---: | ---: | ---: | :--- |",
            ]
            for h in hits:
                t = h["title"].replace("|", "/")
                lfr = f"{h['like_fan_ratio']:.2f}x" if h.get("like_fan_ratio") is not None else "-"
                fc = format_num(h["followers"]) if h.get("followers") is not None else "-"
                tbl.append(
                    f"| {h['published_at']} | {h['author']} | {fc} | {t} | {format_num(h['digg_count'])} | "
                    f"{format_pct(h['collect_like_ratio'])} | {lfr} | [查看]({h['url']}) |"
                )
            fenced, _ = wrap_untrusted_data("\n".join(tbl), label="untrusted_douyin_topic")
            lines.append(fenced)

        if r.get("evidence_transcripts"):
            lines.append("")
            lines.append("**头部低粉样本口播切角速览：**")
            for ev in r["evidence_transcripts"]:
                lines.append(f"- 《{ev['title']}》：{ev['snippet']}")

        if not hits and r.get("big_account_hits"):
            lines.append("")
            lines.append(f"- *参考：近期大号样本（粉丝 > {format_num(th['max_followers'])}）*：")
            for b in r["big_account_hits"]:
                lines.append(f"  - {b['author']}（{format_num(b['followers'])} 粉，{b['published_at']}）：《{b['title']}》（{format_num(b['digg_count'])} 赞）")

        lines.append("")

    return "\n".join(lines).rstrip()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 9: Topic Search-Result Low-Follower Viral Validator (GO / CAUTION / NO-GO gate)."
    )
    parser.add_argument("--topic", default="", help="Single candidate topic keyword to validate")
    parser.add_argument("--topics", default="", help="Comma-separated batch of up to 5 candidate topics for PK ranking")
    parser.add_argument("--recent-days", type=int, default=30, help="Recency window in days (default: 30)")
    parser.add_argument("--max-followers", type=int, default=50000, help="Max follower count for 'low-follower' creator (default: 50000)")
    parser.add_argument("--min-likes", type=int, default=500, help="Min likes for a proven viral hit (default: 500)")
    parser.add_argument("--min-ratio", type=float, default=0.3, help="Min like/follower ratio for low-follower breakout (default: 0.3)")
    parser.add_argument("--media-type", choices=["video", "image-text", "both"], default="video", help="Search video, image-text, or both")
    parser.add_argument("--count", type=int, default=15, help="Max search items to inspect per topic (default: 15)")
    parser.add_argument("--fast", action="store_true", help="Skip fetching top-2 video transcripts for faster batch triage")
    parser.add_argument("--export-brief", default="", help="Optional path to save Markdown validation report")
    parser.add_argument("--no-cache", action="store_true", help="Bypass 5-minute local TTL cache")
    parser.add_argument("--anonymize", action="store_true", help="Anonymize creator nicknames")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    parser.add_argument("--demo", action="store_true", help="Run offline 3-topic demo (GO / CAUTION / NO-GO)")
    args = parser.parse_args()

    try:
        rep = run_topic_validator(args)
        print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
