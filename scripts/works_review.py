#!/usr/bin/env python3
"""Combo 6: Creator works 4-quadrant review, follower-ratio & velocity tracker + safe publish preview (stdlib only).

SAFETY HARD LINE:
- `publish-prep` ONLY allows `--visibility private` (private_status=1) or `--visibility friends` (private_status=2).
- It strictly refuses silent public publishing (`private_status=0`) and HARD-BLOCKS commands if title fails compliance.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from comment_guard import audit_video_title
from dy_common import (
    DouyinCLIError,
    clean_one_line,
    fetch_own_follower_count,
    format_num,
    format_pct,
    format_ts,
    load_demo_data,
    normalize_pack_item,
    print_error_and_exit,
    quote_for_shell,
    run_cli,
    run_cli_cached,
    safe_ratio,
    state_dir,
    unwrap_response,
)


def _fetch_own_works_live(count: int, use_cache: bool = True) -> List[Dict[str, Any]]:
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
        payload = run_cli_cached("review_own_works", args, ttl_sec=300, use_cache=use_cache)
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


def _history_file_path() -> Path:
    return state_dir() / "works-history.jsonl"


def _load_latest_snapshot() -> Optional[Dict[str, Any]]:
    path = _history_file_path()
    if not path.is_file():
        return None
    try:
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return None
        parsed = json.loads(lines[-1])
        return parsed if isinstance(parsed, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _append_snapshot(rows: List[Dict[str, Any]], followers: Optional[int]) -> str:
    path = _history_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    snap = {
        "captured_at": dt.datetime.now().isoformat(timespec="seconds"),
        "followers": followers,
        "works": {
            r["video_id"]: {
                "digg": r["digg_count"],
                "collect": r["collect_count"],
                "comment": r["comment_count"],
                "share": r["share_count"],
            }
            for r in rows
            if r.get("video_id")
        },
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(snap, ensure_ascii=False) + "\n")
    return snap["captured_at"]


def run_review(args: argparse.Namespace) -> Dict[str, Any]:
    if args.demo:
        demo = load_demo_data()
        works = [normalize_pack_item(x) for x in (demo.get("my_works") or [])][: args.count]
        prof = demo.get("my_profile") or {}
        own_followers: Optional[int] = int(prof["FollowerCount"]) if isinstance(prof.get("FollowerCount"), int) else None
    else:
        use_cache = not getattr(args, "no_cache", False) and not getattr(args, "track", False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_works = pool.submit(_fetch_own_works_live, args.count, use_cache)
            f_fans = pool.submit(fetch_own_follower_count, use_cache, 300)
            works = f_works.result()
            own_followers = f_fans.result()

    prev_snap = _load_latest_snapshot() if getattr(args, "track", False) and not args.demo else None
    prev_works = (prev_snap or {}).get("works") or {}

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
        lfr = safe_ratio(digg, own_followers) if own_followers and own_followers > 0 else None
        clr = safe_ratio(collect, digg)
        cmr = safe_ratio(comment, digg)
        shr = safe_ratio(share, digg)
        quad = _classify_quadrant(digg, collect, comment, share)
        quad_counts[quad] = quad_counts.get(quad, 0) + 1

        prev = prev_works.get(w["video_id"]) if isinstance(prev_works, dict) else None
        digg_delta = (digg - int(prev.get("digg", 0))) if isinstance(prev, dict) else None
        collect_delta = (collect - int(prev.get("collect", 0))) if isinstance(prev, dict) else None
        velocity_tag = ""
        if digg_delta is not None and digg_delta >= max(50, int(digg * 0.08)):
            velocity_tag = f"二次起量 (+{format_num(digg_delta)}赞)"

        rows.append(
            {
                "video_id": w["video_id"],
                "title": clean_one_line(w["title"], 52),
                "published_at": format_ts(w["create_time"], "%Y-%m-%d"),
                "digg_count": digg,
                "collect_count": collect,
                "comment_count": comment,
                "share_count": share,
                "like_fan_ratio": round(lfr, 3) if lfr is not None else None,
                "collect_like_ratio": round(clr, 3),
                "comment_like_ratio": round(cmr, 3),
                "share_like_ratio": round(shr, 3),
                "digg_delta": digg_delta,
                "collect_delta": collect_delta,
                "velocity_tag": velocity_tag,
                "quadrant": quad,
                "url": w["share_url"],
            }
        )

    tracking_info = None
    if getattr(args, "track", False):
        if args.demo:
            tracking_info = {"enabled": True, "saved": False, "note": "Demo 模式不写入真实历史快照文件"}
        else:
            captured_at = _append_snapshot(rows, own_followers)
            prev_followers = (prev_snap or {}).get("followers")
            follower_delta = (
                own_followers - int(prev_followers)
                if own_followers is not None and isinstance(prev_followers, int)
                else None
            )
            tracking_info = {
                "enabled": True,
                "saved": True,
                "captured_at": captured_at,
                "previous_captured_at": (prev_snap or {}).get("captured_at"),
                "follower_delta": follower_delta,
            }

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
                    "like_fan_ratio",
                    "collect_like_ratio",
                    "comment_like_ratio",
                    "share_like_ratio",
                    "digg_delta",
                    "collect_delta",
                    "url",
                ],
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(rows)

    return {
        "mode": "demo" if args.demo else "live",
        "own_followers": own_followers,
        "total_works": len(rows),
        "quadrant_summary": quad_counts,
        "tracking": tracking_info,
        "csv_exported": str(args.csv) if args.csv else "",
        "works": rows,
    }


def render_review_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 实测]"
    fan_str = f" | 当前粉丝：**{format_num(rep['own_followers'])}**" if rep.get("own_followers") is not None else ""
    lines = [
        f"# 个人作品四象限复盘报告 {mode_tag}",
        "",
        f"- 复盘样本：最近 **{rep['total_works']}** 条作品{fan_str}"
        + (f" | 已导出 CSV：`{rep['csv_exported']}`" if rep["csv_exported"] else ""),
    ]
    if rep.get("tracking"):
        tr = rep["tracking"]
        if tr.get("previous_captured_at"):
            fd = tr.get("follower_delta")
            fd_str = f" | 粉丝变动：`{fd:+d}`" if isinstance(fd, int) else ""
            lines.append(f"- 趋势对比基准：`{tr['previous_captured_at']}` → `{tr['captured_at']}`{fd_str}")
        elif tr.get("saved"):
            lines.append(f"- 已写入首条历史快照（`{tr['captured_at']}`），下次运行 `--track` 即可自动计算单条作品增速。")
        elif tr.get("note"):
            lines.append(f"- 趋势追踪：{tr['note']}")

    lines.extend(
        [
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
    )

    if not rep["works"]:
        lines.append("当前账号暂未读取到公开作品。")
        return "\n".join(lines)

    has_delta = any(w.get("digg_delta") is not None for w in rep["works"])
    if has_delta:
        lines.append("| 发布日期 | 标题 | 四象限 | 赞 (Δ) | 藏 | 评 | 转 | 赞粉比 | 藏赞比 | 评赞比 | 转赞比 |")
        lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    else:
        lines.append("| 发布日期 | 标题 | 四象限 | 赞 | 藏 | 评 | 转 | 赞粉比 | 藏赞比 | 评赞比 | 转赞比 |")
        lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")

    for w in rep["works"]:
        t = w["title"].replace("|", "/")
        lfr = f"{w['like_fan_ratio']:.2f}x" if w.get("like_fan_ratio") is not None else "-"
        digg_cell = format_num(w["digg_count"])
        if has_delta and w.get("digg_delta") is not None:
            digg_cell += f" ({w['digg_delta']:+d})"
        lines.append(
            f"| {w['published_at']} | [{t}]({w['url']}) | {w['quadrant']} | {digg_cell} | "
            f"{format_num(w['collect_count'])} | {format_num(w['comment_count'])} | {format_num(w['share_count'])} | "
            f"{lfr} | {format_pct(w['collect_like_ratio'])} | {format_pct(w['comment_like_ratio'])} | {format_pct(w['share_like_ratio'])} |"
        )

    surging = [w for w in rep["works"] if w.get("velocity_tag")]
    if surging:
        lines.extend(["", "## 三、二次起量 / 增速黑马预警", ""])
        for w in surging:
            lines.append(f"- **{w['title']}**：{w['velocity_tag']}（建议立刻巡检评论区并用高赞追问拆续集）")

    return "\n".join(lines)


def run_publish_prep(args: argparse.Namespace) -> Dict[str, Any]:
    visibility_map = {"private": 1, "friends": 2}
    if args.visibility not in visibility_map:
        raise DouyinCLIError(
            "Safety policy violation: publish-prep ONLY allows --visibility private (private_status=1) "
            "or --visibility friends (private_status=2). Never silently publish publicly; verify on mobile Douyin first."
        )
    private_status = visibility_map[args.visibility]
    shell_style = getattr(args, "shell", "posix") or "posix"

    title = (args.title or "").strip()
    if args.demo and not title:
        title = "零依赖命令行实测：30 秒完成抖音选题复盘 #效率工具 #AI工作流"
    if not title:
        raise DouyinCLIError("Missing --title. Provide the exact confirmed video title (or pass --demo).")

    warnings: List[str] = []
    blockers: List[str] = []

    title_audit = audit_video_title(title)
    if not title_audit["passed"]:
        for r in title_audit["reasons"]:
            blockers.append(f"标题合规拦截：{r}")

    publish_way_name = getattr(args, "publish_way", "video") or "video"
    publish_way = 1 if publish_way_name == "slides" else 0
    download_type = 1 if getattr(args, "download", "allow") == "disallow" else 0

    video_info: Dict[str, Any] = {"path": args.video or "(demo-sample.mp4)", "exists": False, "size_mb": None}
    upload_speed_kbps = float(getattr(args, "upload_speed_kbps", 0) or 0)
    if args.demo and not args.video:
        video_info = {"path": "./outputs/demo-preview.mp4", "exists": True, "size_mb": 24.5, "simulated": True}
    elif args.video:
        vp = Path(args.video).expanduser()
        if vp.is_file():
            size_bytes = vp.stat().st_size
            size_mb = round(size_bytes / (1024 * 1024), 2)
            min_safe_kbps = round((size_bytes / 1024.0) / 100.0, 1)  # leave 20s margin inside hardcoded 120s timeout
            video_info = {
                "path": str(vp),
                "exists": True,
                "size_mb": size_mb,
                "min_safe_upload_kbps": min_safe_kbps,
            }
            if upload_speed_kbps > 0:
                est_sec = round((size_bytes / 1024.0) / upload_speed_kbps, 1)
                video_info["estimated_upload_sec"] = est_sec
                if est_sec > 105:
                    max_safe_mb = round((upload_speed_kbps * 100.0) / 1024.0, 1)
                    warnings.append(
                        f"按当前上行 {upload_speed_kbps:.0f} KB/s 估算上传需 {est_sec}s，极易触发官方 120 秒硬超时！建议先压缩至 <= {max_safe_mb} MB 或切换更高速上行网络。"
                    )
            elif size_mb > 80:
                warnings.append(
                    f"视频体积 {size_mb} MB 较大（120 秒超时内稳妥上传需上行 >= {min_safe_kbps} KB/s）：建议先用 ffmpeg 压缩至 30–60 MB 后再上传。"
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
                blockers.append("封面图超过 300 MiB 上限，必须先压缩。")
        elif args.demo:
            cover_info = {"path": args.cover, "exists": True, "size_mb": 0.4, "simulated": True}
        else:
            warnings.append(f"本地封面文件不存在：{args.cover}")

    publish_payload: Dict[str, Any] = {
        "video_id": "<STEP1_ENCRYPTED_VIDEO_ID>",
        "text": title,
        "private_status": private_status,
        "publish_way": publish_way,
        "download_type": download_type,
    }
    if args.cover:
        publish_payload["custom_cover_image_url"] = "<STEP2_UPLOADED_IMAGE_ID>"
    elif args.cover_tsp is not None:
        publish_payload["cover_tsp"] = args.cover_tsp

    commands: List[str] = []
    blocked = len(blockers) > 0
    if blocked:
        commands = [
            "# [BLOCKED] 标题或素材未通过本地合规硬门禁，已禁止生成上传与投稿命令。",
            "# 请先修改标题/素材并重新运行 publish-prep 通过校验。",
        ]
    else:
        step_num = 1
        q = lambda v: quote_for_shell(v, shell_style)
        commands.extend(
            [
                f"# Step {step_num} (dry-run first): upload video and capture encrypted video_id",
                f"douyin-open-cli video upload --file {q(video_info['path'])} --dry-run",
                "# After confirming file, run with --yes:",
                f"# douyin-open-cli video upload --file {q(video_info['path'])} --yes",
            ]
        )
        if args.cover:
            step_num += 1
            commands.extend(
                [
                    "",
                    f"# Step {step_num} (optional custom cover): upload cover image and capture image_id",
                    f"douyin-open-cli video upload-image --file {q(cover_info['path'])} --dry-run",
                    "# After confirming cover, run with --yes:",
                    f"# douyin-open-cli video upload-image --file {q(cover_info['path'])} --yes",
                ]
            )
        step_num += 1
        if shell_style == "powershell":
            commands.extend(
                [
                    "",
                    f"# Step {step_num} (PowerShell UTF-8 no-BOM file payload, private_status={private_status}):",
                    f"[System.IO.File]::WriteAllText('publish.json', {q(json.dumps(publish_payload, ensure_ascii=False))}, (New-Object System.Text.UTF8Encoding($false)))",
                    "douyin-open-cli video publish --data '@publish.json' --dry-run",
                    "# Only after user confirms final title/cover/visibility, replace --dry-run with --yes.",
                ]
            )
        else:
            commands.extend(
                [
                    "",
                    f"# Step {step_num} (non-public preview ONLY, private_status={private_status}): verify payload with --dry-run first",
                    f"douyin-open-cli video publish --data {q(json.dumps(publish_payload, ensure_ascii=False))} --dry-run",
                    "# Only after user confirms final title/cover/visibility, replace --dry-run with --yes.",
                ]
            )

    return {
        "mode": "demo" if args.demo else "live",
        "shell": shell_style,
        "visibility": args.visibility,
        "private_status": private_status,
        "publish_way": publish_way_name,
        "download_allowed": download_type == 0,
        "blocked": blocked,
        "blockers": blockers,
        "video": video_info,
        "cover": cover_info if args.cover else None,
        "title": title,
        "title_audit": title_audit,
        "warnings": warnings,
        "publish_payload_template": publish_payload,
        "commands": commands,
        "safety_policy": "Locked to non-public visibility (private/friends), hard-blocks non-compliant titles, and emits --dry-run commands only.",
    }


def render_publish_markdown(rep: Dict[str, Any]) -> str:
    mode_tag = "[DEMO 离线示例]" if rep["mode"] == "demo" else "[LIVE 预检]"
    vis_desc = "仅自己可见" if rep["private_status"] == 1 else "仅好友可见"
    lines = [
        f"# 非公开预演投稿方案（{vis_desc} · 严禁静默公开）{mode_tag}",
        "",
        f"- **可见范围**：`{rep['visibility']}` (`private_status: {rep['private_status']}`，{vis_desc}) | **体裁**：`{rep['publish_way']}` | **允许下载**：{'是' if rep['download_allowed'] else '否'}",
        f"- **视频文件**：`{rep['video']['path']}`（存在：{'是' if rep['video']['exists'] else '否'}，大小：{rep['video']['size_mb']} MB）",
    ]
    if rep["cover"]:
        lines.append(
            f"- **自定义封面**：`{rep['cover']['path']}`（存在：{'是' if rep['cover']['exists'] else '否'}，大小：{rep['cover']['size_mb']} MB）"
        )
    lines.append(f"- **最终确认标题**：{rep['title']}")
    lines.append("")

    if rep["blockers"]:
        lines.append("## 合规硬拦截（BLOCK）")
        lines.append("")
        for b in rep["blockers"]:
            lines.append(f"- [BLOCK] {b}")
        lines.append("")

    if rep["warnings"]:
        lines.append("## 风险预警")
        lines.append("")
        for w in rep["warnings"]:
            lines.append(f"- [WARN] {w}")
        lines.append("")

    if not rep["blockers"] and not rep["warnings"]:
        lines.append("## 风险与合规检查\n\n- PASS：本地文件体积与标题合规初检全部通过。\n")

    lines.append("## 投稿 JSON 载荷模板")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(rep["publish_payload_template"], ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    shell_lang = "powershell" if rep.get("shell") == "powershell" else "bash"
    lines.append("## 分步执行命令（先 `--dry-run`，确认后再人工改 `--yes`）")
    lines.append("")
    lines.append(f"```{shell_lang}")
    lines.extend(rep["commands"])
    lines.append("```")
    lines.append("")
    lines.append("> 确认提示：上传视频、上传封面、私密投稿为 3 个独立步骤。若某一步超时或状态不明，请先查 `douyin-open-cli video list` 核对，严禁自动重试导致重复投稿。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combo 6: Creator works 4-quadrant review, velocity tracker & non-public publish preview assistant."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rev = sub.add_parser("review", help="Classify your published works into 4 engagement quadrants + follower ratio")
    p_rev.add_argument("--count", type=int, default=20, help="Number of recent works to review (default: 20)")
    p_rev.add_argument("--track", action="store_true", help="Record snapshot & compute per-work velocity delta since last run")
    p_rev.add_argument("--no-cache", action="store_true", help="Bypass 5-minute local TTL cache (always bypassed with --track)")
    p_rev.add_argument("--csv", default="", help="Optional CSV export path")
    p_rev.add_argument("--json", action="store_true", help="Output raw JSON")
    p_rev.add_argument("--demo", action="store_true", help="Run with offline synthetic demo data")

    p_pub = sub.add_parser("publish-prep", help="Prepare a non-public (private/friends) publish dry-run plan")
    p_pub.add_argument("--video", default="", help="Local video file path")
    p_pub.add_argument("--cover", default="", help="Optional local custom cover image path")
    p_pub.add_argument("--title", default="", help="Confirmed video title text (up to 1000 chars)")
    p_pub.add_argument("--cover-tsp", type=float, default=None, help="Optional cover frame timestamp in seconds")
    p_pub.add_argument("--upload-speed-kbps", type=float, default=0.0, help="Optional measured uplink speed (KB/s) to estimate 120s timeout risk")
    p_pub.add_argument("--publish-way", choices=["video", "slides"], default="video", help="Normal video or slides publish")
    p_pub.add_argument("--download", choices=["allow", "disallow"], default="allow", help="Allow viewers to download video")
    p_pub.add_argument(
        "--visibility",
        default="private",
        help="Locked to 'private' (private_status=1) or 'friends' (private_status=2); refuses 'public'",
    )
    p_pub.add_argument("--shell", choices=["posix", "powershell"], default="posix", help="Shell syntax for generated commands")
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
