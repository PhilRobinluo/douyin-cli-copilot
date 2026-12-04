#!/usr/bin/env python3
"""Combo 6: Creator works 4-quadrant review + private-only publish preview assistant (stdlib only).

SAFETY HARD LINE:
- `publish-prep` ONLY generates `private_status: 1` (private / self-only) preview payloads and `--dry-run` commands.
- It NEVER uploads files or publishes publicly on its own.
"""

from __future__ import annotations

import argparse
import csv
import json
import shlex
from pathlib import Path
from typing import Any, Dict, List

from comment_guard import audit_outbound_reply
from dy_common import (
    DouyinCLIError,
    clean_one_line,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    print_error_and_exit,
    run_cli,
    safe_ratio,
    unwrap_response,
)


def _fetch_own_works_live(count: int) -> List[Dict[str, Any]]:
    """Fetch own published works using millisecond Cursor pagination."""
    items: List[Dict[str, Any]] = []
    seen = set()
    max_time = 0
    max_pages = max(2, (count // 20) + 4)

    for _ in range(max_pages):
        if len(items) >= count:
            break
        batch = min(30, max(1, count - len(items)))
        args = ["video", "list", "--count", str(batch)]
        if max_time > 0:
            args.extend(["--max-time", str(max_time)])
        payload = run_cli(args)
        data, _ = unwrap_response(payload)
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
            if len(items) >= count:
                break

        has_more = bool(data.get("HasMore"))
        next_cursor = int(data.get("Cursor") or 0)
        if not has_more or next_cursor <= 0 or (max_time > 0 and next_cursor >= max_time):
            break
        max_time = next_cursor

    return items[:count]


def _classify_quadrant(digg: int, collect: int, comment: int, share: int) -> str:
    if digg <= 0:
        return "待起量观察"
    clr = safe_ratio(collect, digg)
    cmr = safe_ratio(comment, digg)
    shr = safe_ratio(share, digg)

    scores = []
    if clr >= 0.35:
        scores.append((clr / 0.35, "资料收藏型"))
    if shr >= 0.18:
        scores.append((shr / 0.18, "转发裂变型"))
    if cmr >= 0.10:
        scores.append((cmr / 0.10, "讨论争议型"))

    if scores:
        scores.sort(key=lambda x: -x[0])
        return scores[0][1]
    return "情绪共鸣型"


def run_review(args: argparse.Namespace) -> Dict[str, Any]:
    if args.demo:
        demo = load_demo_data()
        works = [normalize_pack_item(x) for x in (demo.get("my_works") or [])][: args.count]
    else:
        works = _fetch_own_works_live(args.count)

    rows: List[Dict[str, Any]] = []
    quad_counts: Dict[str, int] = {
        "资料收藏型": 0,
        "转发裂变型": 0,
        "讨论争议型": 0,
        "情绪共鸣型": 0,
        "待起量观察": 0,
    }

    for w in works:
        digg = w["digg_count"]
        collect = w["collect_count"]
        comment = w["comment_count"]
        share = w["share_count"]
        clr = safe_ratio(collect, digg)
        cmr = safe_ratio(comment, digg)
        shr = safe_ratio(share, digg)
        quad = _classify_quadrant(digg, collect, comment, share)
        quad_counts[quad] = quad_counts.get(quad, 0) + 1
        rows.append(
            {
                "video_id": w["video_id"],
                "title": clean_one_line(w["title"], 52),
                "published_at": format_ts(w["create_time"], "%Y-%m-%d"),
                "digg_count": digg,
                "collect_count": collect,
                "comment_count": comment,
                "share_count": share,
                "collect_like_ratio": round(clr, 3),
                "comment_like_ratio": round(cmr, 3),
                "share_like_ratio": round(shr, 3),
                "quadrant": quad,
                "url": w["share_url"],
            }
        )

    if args.csv:
        csv_path = Path(args.csv).expanduser()
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=[
                    "video_id",
                    "published_at",
                    "title",
                    "quadrant",
                    "digg_count",
                    "collect_count",
                    "comment_count",
                    "share_count",
                    "collect_like_ratio",
                    "comment_like_ratio",
                    "share_like_ratio",
                    "url",
                ],
            )
            writer.writeheader()
            writer.writerows(rows)

    return {
        "mode": "demo" if args.demo else "live",
        "total_works": len(rows),
        "quadrant_summary": quad_counts,
        "csv_exported": str(args.csv) if args.csv else "",
        "works": rows,
    }


def render_review_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    lines = [
        f"# 个人作品四象限复盘报告 {mode_tag}",
        "",
        f"- 复盘样本：最近 **{rep['total_works']}** 条作品" + (f" | 已导出 CSV：`{rep['csv_exported']}`" if rep["csv_exported"] else ""),
        "",
        "## 一、四象限分布",
        "",
        "| 象限类型 | 作品数 | 典型特征与复用建议 |",
        "| :--- | ---: | :--- |",
        f"| 资料收藏型 | {rep['quadrant_summary'].get('资料收藏型', 0)} | 藏赞比 >= 35%，高搜索长尾价值，适合做成系列合集或图文对照卡 |",
        f"| 转发裂变型 | {rep['quadrant_summary'].get('转发裂变型', 0)} | 转赞比 >= 18%，社交货币属性强，适合放大行业真话与避坑清单 |",
        f"| 讨论争议型 | {rep['quadrant_summary'].get('讨论争议型', 0)} | 评赞比 >= 10%，互动密度高，优先从评论区追问里直接拆续集 |",
        f"| 情绪共鸣型 | {rep['quadrant_summary'].get('情绪共鸣型', 0)} | 以顺手点赞为主，建议中段加 1 个可立刻照抄的具象步骤拉升收藏 |",
        "",
        "## 二、作品明细榜",
        "",
    ]

    if not rep["works"]:
        lines.append("当前账号暂未读取到公开作品。")
        return "\n".join(lines)

    lines.append("| 发布日期 | 标题 | 四象限 | 赞 | 藏 | 评 | 转 | 藏赞比 | 评赞比 | 转赞比 |")
    lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for w in rep["works"]:
        t = w["title"].replace("|", "/")
        lines.append(
            f"| {w['published_at']} | [{t}]({w['url']}) | {w['quadrant']} | {format_num(w['digg_count'])} | "
            f"{format_num(w['collect_count'])} | {format_num(w['comment_count'])} | {format_num(w['share_count'])} | "
            f"{format_pct(w['collect_like_ratio'])} | {format_pct(w['comment_like_ratio'])} | {format_pct(w['share_like_ratio'])} |"
        )
    return "\n".join(lines)


def run_publish_prep(args: argparse.Namespace) -> Dict[str, Any]:
    # Hard safety guardrail: refuse non-private visibility
    if args.visibility != "private":
        raise DouyinCLIError(
            "Safety policy violation: publish-prep ONLY allows --visibility private (private_status=1). "
            "Upload as private first, verify cover/audio/subtitles on mobile Douyin, then switch to public manually."
        )

    title = (args.title or "").strip()
    if args.demo and not title:
        title = "零依赖命令行实测：30 秒完成抖音选题复盘 #效率工具 #AI工作流"
    if not title:
        raise DouyinCLIError("Missing --title. Provide the exact confirmed video title (or pass --demo).")

    warnings: List[str] = []
    if len(title) > 1000:
        warnings.append(f"标题长度 {len(title)} 字超过抖音上限 1000 字，必须精简。")

    title_audit = audit_outbound_reply(title)
    if not title_audit["passed"]:
        warnings.extend([f"标题合规预警：{r}" for r in title_audit["reasons"]])

    video_info: Dict[str, Any] = {"path": args.video or "(demo-sample.mp4)", "exists": False, "size_mb": None}
    if args.demo and not args.video:
        video_info = {"path": "./outputs/demo-preview.mp4", "exists": True, "size_mb": 24.5, "simulated": True}
    elif args.video:
        vp = Path(args.video).expanduser()
        if vp.is_file():
            size_mb = round(vp.stat().st_size / (1024 * 1024), 2)
            video_info = {"path": str(vp), "exists": True, "size_mb": size_mb}
            if size_mb > 80:
                warnings.append(
                    f"视频体积 {size_mb} MB 较大：官方 CLI 上传存在 120 秒超时限制，建议先用 ffmpeg 压缩至 30–60 MB 后再上传。"
                )
        else:
            warnings.append(f"本地视频文件不存在：{args.video}")

    cover_info: Dict[str, Any] = {"path": "", "exists": False, "size_mb": None}
    if args.cover:
        cp = Path(args.cover).expanduser()
        if cp.is_file():
            size_mb = round(cp.stat().st_size / (1024 * 1024), 2)
            cover_info = {"path": str(cp), "exists": True, "size_mb": size_mb}
            if size_mb > 300:
                warnings.append("封面图超过 300 MiB 上限，请压缩。")
        elif args.demo:
            cover_info = {"path": args.cover, "exists": True, "size_mb": 0.4, "simulated": True}
        else:
            warnings.append(f"本地封面文件不存在：{args.cover}")

    publish_payload: Dict[str, Any] = {
        "video_id": "<STEP1_ENCRYPTED_VIDEO_ID>",
        "text": title,
        "private_status": 1,  # 1 = private (only visible to self)
        "publish_way": 0,
    }
    if args.cover:
        publish_payload["custom_cover_image_url"] = "<STEP2_UPLOADED_IMAGE_ID>"
    elif args.cover_tsp is not None:
        publish_payload["cover_tsp"] = args.cover_tsp

    step_num = 1
    commands: List[str] = [
        f"# Step {step_num} (dry-run first): upload video and capture encrypted video_id",
        f"douyin-open-cli video upload --file {shlex.quote(video_info['path'])} --dry-run",
        f"# After confirming file, run with --yes:",
        f"# douyin-open-cli video upload --file {shlex.quote(video_info['path'])} --yes",
    ]
    if args.cover:
        step_num += 1
        commands.extend(
            [
                "",
                f"# Step {step_num} (optional custom cover): upload cover image and capture image_id",
                f"douyin-open-cli video upload-image --file {shlex.quote(cover_info['path'])} --dry-run",
                f"# After confirming cover, run with --yes:",
                f"# douyin-open-cli video upload-image --file {shlex.quote(cover_info['path'])} --yes",
            ]
        )
    step_num += 1
    commands.extend(
        [
            "",
            f"# Step {step_num} (private preview ONLY, private_status=1): verify payload with --dry-run first",
            f"douyin-open-cli video publish --data {shlex.quote(json.dumps(publish_payload, ensure_ascii=False))} --dry-run",
            "# Only after user confirms final title/cover/private visibility, replace --dry-run with --yes.",
        ]
    )

    return {
        "mode": "demo" if args.demo else "live",
        "visibility": "private",
        "private_status": 1,
        "video": video_info,
        "cover": cover_info if args.cover else None,
        "title": title,
        "warnings": warnings,
        "publish_payload_template": publish_payload,
        "commands": commands,
        "safety_policy": "Locked to private_status=1 and --dry-run command generation. Never publishes publicly automatically.",
    }


def render_publish_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 预检]"
    lines = [
        f"# 私密预演投稿方案（仅自己可见 · 严禁静默公开）{mode_tag}",
        "",
        f"- **可见范围**：`private` (`private_status: 1`，仅作者本人可见)",
        f"- **视频文件**：`{rep['video']['path']}`（存在：{'是' if rep['video']['exists'] else '否'}，大小：{rep['video']['size_mb']} MB）",
    ]
    if rep["cover"]:
        lines.append(
            f"- **自定义封面**：`{rep['cover']['path']}`（存在：{'是' if rep['cover']['exists'] else '否'}，大小：{rep['cover']['size_mb']} MB）"
        )
    lines.append(f"- **最终确认标题**：{rep['title']}")
    lines.append("")

    if rep["warnings"]:
        lines.append("## 风险与合规检查预警")
        lines.append("")
        for w in rep["warnings"]:
            lines.append(f"- [WARN] {w}")
        lines.append("")
    else:
        lines.append("## 风险与合规检查\n\n- PASS：本地文件体积与标题合规初检通过。\n")

    lines.append("## 私密投稿 JSON 载荷模板")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(rep["publish_payload_template"], ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    lines.append("## 分步执行命令（先 `--dry-run`，确认后再人工改 `--yes`）")
    lines.append("")
    lines.append("```bash")
    lines.extend(rep["commands"])
    lines.append("```")
    lines.append("")
    lines.append("> 确认提示：上传视频、上传封面、私密投稿为 3 个独立步骤。若某一步超时或状态不明，请先查 `douyin-open-cli video list` 核对，严禁自动重试导致重复投稿。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 6: Creator works 4-quadrant review & private-only publish preview assistant."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rev = sub.add_parser("review", help="Classify your published works into 4 engagement quadrants")
    p_rev.add_argument("--count", type=int, default=20, help="Number of recent works to review (default: 20)")
    p_rev.add_argument("--csv", default="", help="Optional CSV export path")
    p_rev.add_argument("--json", action="store_true", help="Output raw JSON")
    p_rev.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")

    p_pub = sub.add_parser("publish-prep", help="Prepare a private-only (--visibility private) publish dry-run plan")
    p_pub.add_argument("--video", default="", help="Local video file path")
    p_pub.add_argument("--cover", default="", help="Optional local custom cover image path")
    p_pub.add_argument("--title", default="", help="Confirmed video title text")
    p_pub.add_argument("--cover-tsp", type=float, default=None, help="Optional cover frame timestamp in seconds")
    p_pub.add_argument(
        "--visibility",
        default="private",
        help="Locked to 'private' (private_status=1) to prevent accidental public publishing",
    )
    p_pub.add_argument("--json", action="store_true", help="Output raw JSON")
    p_pub.add_argument("--demo", action="store_true", help="Run with offline synthetic demo parameters")

    args = parser.parse_args()
    try:
        if args.command == "review":
            rep = run_review(args)
            print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_review_markdown(rep))
        else:
            rep = run_publish_prep(args)
            print(json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_publish_markdown(rep))
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
