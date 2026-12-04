#!/usr/bin/env python3
"""Zero-dependency 1080x1440 shareable card studio (SVG + self-contained HTML + optional headless PNG).

Advantages over Playwright-only card generators:
- ZERO `pip install`, ZERO 300MB browser download required — renders razor-sharp 1080x1440 SVG + HTML out-of-the-box.
- Optional `--png` uses existing system Chrome/Chromium/Edge headless if available (falls back cleanly to SVG/HTML).
- Privacy-safe by design: cards ONLY include aggregate numbers, contrast lines, and anonymized/approved labels — never raw watch lists.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dy_common import (
    DouyinCLIError,
    REPO_URL,
    clean_one_line,
    format_num,
    format_pct,
    print_error_and_exit,
)
from mirror_digest import run_mirror_digest
from works_review import run_review

E = html.escape
FONT_SANS = "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif"
FONT_MONO = "'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"


def _derive_mirror_story(mirror: Dict[str, Any], tone: str = "warm") -> Dict[str, Any]:
    hist = int(mirror.get("history_sampled") or 0)
    watched_no_like = int(mirror.get("watched_not_liked_count") or 0)
    liked = max(0, hist - watched_no_like)
    like_interval = round(hist / liked) if liked > 0 else 0
    passive_pct = format_pct(float(mirror.get("passive_scroll_ratio") or 0.0))
    ghost_cnt = int(mirror.get("ghost_following_count") or 0)
    follow_cnt = int(mirror.get("following_sampled") or 0)
    ghost_pct = format_pct(ghost_cnt / follow_cnt) if follow_cnt > 0 else "0.0%"
    terms = [x["term"] for x in (mirror.get("top_interest_terms") or [])[:4]]
    top_term = terms[0] if terms else "效率内容"
    second_term = terms[1] if len(terms) > 1 else "生活日常"
    peaks = mirror.get("peak_hours") or []
    peak_str = peaks[0]["hour"] if peaks else "22:00"
    late_cnt = int(mirror.get("late_night_count") or 0)
    late_nights = int(mirror.get("late_night_nights") or 0)
    search_cnt = int(mirror.get("encrypted_search_count") or len(mirror.get("recent_search_words") or []))

    if tone == "sharp":
        persona = f"收藏夹里的{top_term}学者，{peak_str} 的纯划水选手"
        note = "别光把干货存进收藏夹吃灰，今晚挑一条真正照着做完。"
    else:
        persona = f"热爱{top_term}，也悄悄偏爱{second_term}的清醒观察者"
        note = "数据只是镜子不是考卷——挑出真正滋养你的 20%，其余放心划走。"

    contrasts = [
        f"纯划水占比 {passive_pct}：最近 {hist} 条里，每看 {like_interval or hist} 条才舍得点 1 个赞。",
        f"关注未刷到占 {ghost_pct}（{ghost_cnt}/{follow_cnt}）：当初热情点关注，后来算法各奔东西。",
        (
            f"凌晨 00-05 点刷了 {late_cnt} 条（集中在 {late_nights} 个晚上）"
            + ("，不算常态熬夜，只是偶发上头。" if late_nights <= 2 else "，夜猫子属性已坐实。")
            if late_cnt > 0
            else "凌晨 00-05 点观看 0 条：作息相当稳健。"
        ),
        f"高频兴趣集中在「{' / '.join(terms[:3]) or top_term}」，这就是算法眼里的你。",
        f"近 7 天主动搜索 {search_cnt} 次（官方 CLI 返回加密词，隐私守得很紧，连算法都替你保密）。",
    ]
    return {
        "persona": persona,
        "note": note,
        "contrasts": contrasts,
        "like_interval_str": f"1 / {like_interval}" if like_interval > 0 else "0 赞",
        "peak_str": peak_str,
        "passive_pct": passive_pct,
        "ghost_str": f"{ghost_cnt} / {follow_cnt}",
        "late_str": f"{late_cnt} 条（{late_nights} 晚）",
        "hist": hist,
    }


def _svg_hour_bars(hour_map: Dict[str, int], x0: int, y0: int, width: int, height: int, hi_color: str, lo_color: str) -> str:
    vals = [int(hour_map.get(str(h), hour_map.get(h, 0)) or 0) for h in range(24)]
    max_v = max(vals) or 1
    col_w = width / 24.0
    parts: List[str] = []
    for h, v in enumerate(vals):
        bh = max(4.0, (v / max_v) * (height - 26))
        bx = x0 + h * col_w + col_w * 0.16
        bw = col_w * 0.68
        by = y0 + (height - 26) - bh
        fill = hi_color if v == max_v and v > 0 else lo_color
        parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{fill}"/>')
        if h % 6 == 0:
            tx = x0 + h * col_w + col_w * 0.5
            parts.append(
                f'<text x="{tx:.1f}" y="{y0 + height - 4}" text-anchor="middle" fill="#6B7280" font-family="{FONT_MONO}" font-size="16">{h:02d}h</text>'
            )
    return "\n  ".join(parts)


def render_checkup_svg(mirror: Dict[str, Any], tone: str = "warm", title_user: str = "授权创作者") -> str:
    story = _derive_mirror_story(mirror, tone=tone)
    today = dt.date.today().strftime("%Y.%m.%d")
    hour_map = mirror.get("hour_distribution") or {}
    bars_svg = _svg_hour_bars(hour_map, 76, 610, 928, 170, "#C8102E", "#D6CFC0")

    rows = [
        ("抽样观看视频", f"{story['hist']} 条", "近 30 天窗口"),
        ("刷屏高峰时段", story["peak_str"], "按当地时区统计"),
        ("点赞出手频率", story["like_interval_str"], f"纯划水 {story['passive_pct']}"),
        ("凌晨 00-05 点", story["late_str"], "核验集中夜数"),
        ("关注未刷到", story["ghost_str"], "幽灵关注诊断"),
    ]
    row_svgs: List[str] = []
    for idx, (k, v, hint) in enumerate(rows):
        ry = 368 + idx * 42
        row_svgs.append(
            f'<line x1="76" y1="{ry - 26}" x2="1004" y2="{ry - 26}" stroke="#E4DEC9" stroke-width="1"/>'
            f'<text x="76" y="{ry}" fill="#374151" font-family="{FONT_SANS}" font-size="21" font-weight="600">{E(k)}</text>'
            f'<text x="540" y="{ry}" fill="#111827" font-family="{FONT_MONO}" font-size="22" font-weight="700">{E(v)}</text>'
            f'<text x="1004" y="{ry}" text-anchor="end" fill="#991B1B" font-family="{FONT_SANS}" font-size="18">{E(hint)}</text>'
        )

    finding_svgs: List[str] = []
    for idx, line in enumerate(story["contrasts"][:5]):
        fy = 855 + idx * 54
        finding_svgs.append(
            f'<circle cx="90" cy="{fy - 7}" r="11" fill="#1F2937"/>'
            f'<text x="90" y="{fy - 1}" text-anchor="middle" fill="#F7F4EC" font-family="{FONT_MONO}" font-size="14" font-weight="700">{idx + 1}</text>'
            f'<text x="116" y="{fy}" fill="#1F2937" font-family="{FONT_SANS}" font-size="21">{E(clean_one_line(line, 44))}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1440" viewBox="0 0 1080 1440" role="img" aria-label="抖音算法体检报告">
  <rect width="1080" height="1440" fill="#F7F4EC"/>
  <rect x="34" y="34" width="1012" height="1372" rx="18" fill="#FBF9F3" stroke="#D8D1C0" stroke-width="2"/>
  <rect x="34" y="34" width="1012" height="10" rx="4" fill="#C8102E"/>

  <!-- Header -->
  <text x="76" y="114" fill="#111827" font-family="{FONT_SANS}" font-size="44" font-weight="800">抖音算法体检报告</text>
  <text x="76" y="148" fill="#6B7280" font-family="{FONT_MONO}" font-size="16" letter-spacing="1.6">DOUYIN ALGORITHM CHECK-UP · OFFICIAL CLI</text>
  <text x="1004" y="108" text-anchor="end" fill="#4B5563" font-family="{FONT_SANS}" font-size="19">受检者：{E(title_user)}</text>
  <text x="1004" y="140" text-anchor="end" fill="#6B7280" font-family="{FONT_MONO}" font-size="17">DATE {today}</text>

  <!-- Diagnosis Box -->
  <rect x="76" y="182" width="928" height="118" rx="12" fill="#FFFDF8" stroke="#C8102E" stroke-width="2"/>
  <rect x="96" y="200" width="92" height="30" rx="6" fill="#C8102E"/>
  <text x="142" y="221" text-anchor="middle" fill="#FFFFFF" font-family="{FONT_SANS}" font-size="16" font-weight="700">核心诊断</text>
  <text x="96" y="274" fill="#111827" font-family="{FONT_SANS}" font-size="29" font-weight="800">{E(clean_one_line(story['persona'], 30))}</text>

  <!-- Red Stamp -->
  <g transform="translate(888, 224) rotate(-14)">
    <circle cx="0" cy="0" r="56" fill="none" stroke="#C8102E" stroke-width="4" stroke-opacity="0.72"/>
    <circle cx="0" cy="0" r="48" fill="none" stroke="#C8102E" stroke-width="1.5" stroke-opacity="0.55"/>
    <text x="0" y="-4" text-anchor="middle" fill="#C8102E" fill-opacity="0.82" font-family="{FONT_SANS}" font-size="20" font-weight="800">算法</text>
    <text x="0" y="22" text-anchor="middle" fill="#C8102E" fill-opacity="0.82" font-family="{FONT_SANS}" font-size="20" font-weight="800">已确诊</text>
  </g>

  <!-- Metrics Table -->
  <text x="76" y="334" fill="#991B1B" font-family="{FONT_SANS}" font-size="18" font-weight="700" letter-spacing="1">一、核心行为检验指标</text>
  {"".join(row_svgs)}

  <!-- 24h Distribution -->
  <text x="76" y="592" fill="#991B1B" font-family="{FONT_SANS}" font-size="18" font-weight="700" letter-spacing="1">二、24 小时刷屏节律分布</text>
  {bars_svg}

  <!-- Findings -->
  <text x="76" y="816" fill="#991B1B" font-family="{FONT_SANS}" font-size="18" font-weight="700" letter-spacing="1">三、临床反差所见（每句均有本机数据支撑）</text>
  {"".join(finding_svgs)}

  <!-- Prescription Note -->
  <rect x="76" y="1142" width="928" height="122" rx="12" fill="#EFEAD9" stroke="#D4CCB7" stroke-width="1.5"/>
  <text x="104" y="1182" fill="#7C2D12" font-family="{FONT_SANS}" font-size="19" font-weight="800">复诊医嘱</text>
  <text x="104" y="1226" fill="#1F2937" font-family="{FONT_SANS}" font-size="24" font-weight="600">{E(clean_one_line(story['note'], 38))}</text>

  <!-- Restrained Attribution Footer -->
  <line x1="76" y1="1306" x2="1004" y2="1306" stroke="#D8D1C0" stroke-width="1.5"/>
  <text x="76" y="1342" fill="#6B7280" font-family="{FONT_SANS}" font-size="15">数据口径：官方 douyin-open-cli 本机授权只读（观看近30天 · 喜欢/收藏/关注全量 · 搜索词加密 · 仅展示汇总）</text>
  <text x="76" y="1374" fill="#111827" font-family="{FONT_MONO}" font-size="16" font-weight="700">Generated by Douyin CLI Copilot · {E(REPO_URL.replace('https://', ''))}</text>
</svg>
"""


def render_receipt_svg(mirror: Dict[str, Any], tone: str = "warm", title_user: str = "授权创作者") -> str:
    story = _derive_mirror_story(mirror, tone=tone)
    today = dt.date.today().strftime("%Y-%m-%d")
    items = [
        ("WATCHED VIDEO SAMPLE", f"{story['hist']} ITEMS"),
        ("PEAK SCROLL HOUR", story["peak_str"]),
        ("PASSIVE SCROLL RATIO", story["passive_pct"]),
        ("LIKE FREQUENCY", story["like_interval_str"]),
        ("LATE NIGHT (00-05)", story["late_str"]),
        ("GHOST FOLLOWING", story["ghost_str"]),
    ]
    rows_svg: List[str] = []
    for idx, (k, v) in enumerate(items):
        y = 330 + idx * 54
        rows_svg.append(
            f'<text x="128" y="{y}" fill="#374151" font-family="{FONT_MONO}" font-size="20">{E(k)}</text>'
            f'<text x="952" y="{y}" text-anchor="end" fill="#111827" font-family="{FONT_MONO}" font-size="21" font-weight="700">{E(v)}</text>'
        )

    notes_svg: List[str] = []
    for idx, line in enumerate(story["contrasts"][:4]):
        y = 752 + idx * 62
        notes_svg.append(
            f'<text x="128" y="{y}" fill="#1F2937" font-family="{FONT_SANS}" font-size="21">* {E(clean_one_line(line, 38))}</text>'
        )

    # Decorative thermal barcode bars
    bc = []
    for i in range(44):
        w = 4 if (i * 7 + 3) % 3 == 0 else (2 if i % 2 == 0 else 6)
        bx = 220 + i * 14
        bc.append(f'<rect x="{bx}" y="1186" width="{w}" height="68" fill="#111827"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1440" viewBox="0 0 1080 1440" role="img" aria-label="抖音深夜算法小票">
  <rect width="1080" height="1440" fill="#111827"/>
  <rect x="84" y="64" width="912" height="1312" rx="10" fill="#FAF9F5"/>

  <text x="540" y="146" text-anchor="middle" fill="#111827" font-family="{FONT_MONO}" font-size="34" font-weight="800" letter-spacing="3">DOUYIN ATTENTION RECEIPT</text>
  <text x="540" y="186" text-anchor="middle" fill="#6B7280" font-family="{FONT_SANS}" font-size="20">个人注意力消费小票 · {E(title_user)} · {today}</text>
  <line x1="128" y1="224" x2="952" y2="224" stroke="#111827" stroke-width="2" stroke-dasharray="8 8"/>

  <text x="540" y="276" text-anchor="middle" fill="#111827" font-family="{FONT_SANS}" font-size="27" font-weight="800">「{E(clean_one_line(story['persona'], 28))}」</text>
  {"".join(rows_svg)}

  <line x1="128" y1="680" x2="952" y2="680" stroke="#111827" stroke-width="2" stroke-dasharray="8 8"/>
  <text x="128" y="714" fill="#6B7280" font-family="{FONT_MONO}" font-size="18" font-weight="700">ITEMIZED CONTRAST NOTES</text>
  {"".join(notes_svg)}

  <line x1="128" y1="1018" x2="952" y2="1018" stroke="#111827" stroke-width="2" stroke-dasharray="8 8"/>
  <text x="540" y="1076" text-anchor="middle" fill="#111827" font-family="{FONT_SANS}" font-size="24" font-weight="700">{E(clean_one_line(story['note'], 34))}</text>
  <text x="540" y="1120" text-anchor="middle" fill="#6B7280" font-family="{FONT_MONO}" font-size="16">LOCAL-ONLY · ZERO UPLOAD · ZERO PLAYWRIGHT</text>

  {"".join(bc)}
  <text x="540" y="1294" text-anchor="middle" fill="#111827" font-family="{FONT_MONO}" font-size="17" font-weight="700">Douyin CLI Copilot · {E(REPO_URL.replace('https://', ''))}</text>
  <text x="540" y="1332" text-anchor="middle" fill="#9CA3AF" font-family="{FONT_MONO}" font-size="14">THANK YOU FOR SCROLLING MINDFULLY</text>
</svg>
"""


def render_creator_svg(review: Dict[str, Any], title_user: str = "创作者") -> str:
    today = dt.date.today().strftime("%Y.%m.%d")
    fans = format_num(review["own_followers"]) if review.get("own_followers") is not None else "-"
    total = int(review.get("total_works") or 0)
    quads = review.get("quadrant_summary") or {}
    works = review.get("works") or []

    quad_defs = [
        ("资料收藏型", "#22D3EE"),
        ("转发裂变型", "#34D399"),
        ("讨论争议型", "#F43F5E"),
        ("情绪共鸣型", "#FBBF24"),
    ]
    max_q = max([int(quads.get(k, 0)) for k, _ in quad_defs] or [1]) or 1
    q_svgs: List[str] = []
    for idx, (label, color) in enumerate(quad_defs):
        cnt = int(quads.get(label, 0))
        y = 408 + idx * 62
        bw = max(18.0, (cnt / max_q) * 560.0)
        q_svgs.append(
            f'<text x="84" y="{y + 22}" fill="#E2E8F0" font-family="{FONT_SANS}" font-size="22" font-weight="600">{E(label)}</text>'
            f'<rect x="248" y="{y}" width="560" height="30" rx="8" fill="#1E293B"/>'
            f'<rect x="248" y="{y}" width="{bw:.1f}" height="30" rx="8" fill="{color}"/>'
            f'<text x="996" y="{y + 22}" text-anchor="end" fill="#F8FAFC" font-family="{FONT_MONO}" font-size="22" font-weight="700">{cnt} 条</text>'
        )

    top_works = sorted(works, key=lambda w: -(w.get("digg_count") or 0))[:4]
    w_svgs: List[str] = []
    for idx, w in enumerate(top_works):
        y = 742 + idx * 124
        lfr = f"{w['like_fan_ratio']:.2f}x" if w.get("like_fan_ratio") is not None else "-"
        clr = format_pct(float(w.get("collect_like_ratio") or 0.0))
        w_svgs.append(
            f'<rect x="84" y="{y}" width="912" height="102" rx="14" fill="#111827" stroke="#334155" stroke-width="1.5"/>'
            f'<text x="112" y="{y + 40}" fill="#F8FAFC" font-family="{FONT_SANS}" font-size="23" font-weight="700">#{idx + 1} {E(clean_one_line(w["title"], 30))}</text>'
            f'<text x="968" y="{y + 40}" text-anchor="end" fill="#22D3EE" font-family="{FONT_MONO}" font-size="20" font-weight="700">{E(w["quadrant"])}</text>'
            f'<text x="112" y="{y + 78}" fill="#94A3B8" font-family="{FONT_MONO}" font-size="18">赞 {format_num(w["digg_count"])} · 藏 {format_num(w["collect_count"])} · 评 {format_num(w["comment_count"])} · 转 {format_num(w["share_count"])}</text>'
            f'<text x="968" y="{y + 78}" text-anchor="end" fill="#34D399" font-family="{FONT_MONO}" font-size="18">赞粉比 {lfr} | 藏赞比 {clr}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1440" viewBox="0 0 1080 1440" role="img" aria-label="抖音创作者四象限战报">
  <defs>
    <linearGradient id="cbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#090D16"/>
      <stop offset="100%" stop-color="#0F172A"/>
    </linearGradient>
    <linearGradient id="topBar" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#22D3EE"/>
      <stop offset="100%" stop-color="#F43F5E"/>
    </linearGradient>
  </defs>
  <rect width="1080" height="1440" fill="url(#cbg)"/>
  <rect x="0" y="0" width="1080" height="10" fill="url(#topBar)"/>

  <text x="84" y="102" fill="#22D3EE" font-family="{FONT_MONO}" font-size="17" font-weight="700" letter-spacing="1.6">DOUYIN CREATOR QUARTERLY CARD · OFFICIAL CLI</text>
  <text x="84" y="164" fill="#F8FAFC" font-family="{FONT_SANS}" font-size="46" font-weight="800">创作者四象限运营战报</text>
  <text x="84" y="206" fill="#94A3B8" font-family="{FONT_SANS}" font-size="21">{E(title_user)} · 统计日期 {today}</text>

  <!-- KPI Cards -->
  <rect x="84" y="242" width="440" height="106" rx="14" fill="#111827" stroke="#1E293B" stroke-width="1.5"/>
  <text x="114" y="282" fill="#94A3B8" font-family="{FONT_SANS}" font-size="18">当前公开粉丝数</text>
  <text x="114" y="328" fill="#22D3EE" font-family="{FONT_MONO}" font-size="38" font-weight="800">{E(fans)}</text>

  <rect x="556" y="242" width="440" height="106" rx="14" fill="#111827" stroke="#1E293B" stroke-width="1.5"/>
  <text x="586" y="282" fill="#94A3B8" font-family="{FONT_SANS}" font-size="18">本次复盘作品样本</text>
  <text x="586" y="328" fill="#34D399" font-family="{FONT_MONO}" font-size="38" font-weight="800">{total} 条</text>

  <text x="84" y="392" fill="#67E8F9" font-family="{FONT_SANS}" font-size="20" font-weight="700">一、内容四象限分布</text>
  {"".join(q_svgs)}

  <text x="84" y="716" fill="#67E8F9" font-family="{FONT_SANS}" font-size="20" font-weight="700">二、代表作品明细（赞粉比 &amp; 藏赞比）</text>
  {"".join(w_svgs)}

  <line x1="84" y1="1296" x2="996" y2="1296" stroke="#1E293B" stroke-width="2"/>
  <text x="84" y="1342" fill="#64748B" font-family="{FONT_SANS}" font-size="16">由官方 douyin-open-cli 本机生成 · 零第三方依赖 · 零数据上传</text>
  <text x="84" y="1378" fill="#E2E8F0" font-family="{FONT_MONO}" font-size="17" font-weight="700">Douyin CLI Copilot · {E(REPO_URL.replace('https://', ''))}</text>
</svg>
"""


def _wrap_html(svg_markup: str, title: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{E(title)}</title>
<style>
  html, body {{ margin: 0; padding: 0; background: #0B1120; display: flex; justify-content: center; align-items: center; min-height: 100vh; }}
  .frame {{ width: 1080px; height: 1440px; max-width: 100vw; height: auto; box-shadow: 0 24px 60px rgba(0,0,0,.45); }}
  svg {{ display: block; width: 100%; height: auto; }}
</style>
</head>
<body><div class="frame">{svg_markup}</div></body>
</html>
"""


def _try_render_png_with_system_chrome(html_path: Path, png_path: Path) -> Tuple[bool, str]:
    candidates = [
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    chrome_bin = next((c for c in candidates if c and Path(c).is_file()), None)
    if not chrome_bin:
        return False, "未检测到本机 Chrome/Chromium，已跳过 PNG 渲染（SVG 与 HTML 卡片已可直接打开或截图）。"
    try:
        proc = subprocess.run(
            [
                chrome_bin,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--window-size=1080,1440",
                f"--screenshot={png_path}",
                html_path.resolve().as_uri(),
            ],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if proc.returncode == 0 and png_path.is_file() and png_path.stat().st_size > 0:
            return True, f"已通过本机 Chrome 无头导出 1080×1440 PNG：{png_path}"
        return False, "本机 Chrome 导出失败，已保留 SVG 与 HTML 卡片。"
    except Exception as exc:
        return False, f"PNG 导出跳过（{exc}），已保留 SVG 与 HTML 卡片。"


def run_card_studio(args: argparse.Namespace) -> Dict[str, Any]:
    style = args.style
    out_base = Path(args.out or f"outputs/douyin-{style}-card").expanduser()
    if out_base.suffix.lower() in (".svg", ".html", ".png"):
        out_base = out_base.with_suffix("")
    out_base.parent.mkdir(parents=True, exist_ok=True)

    user_label = args.name or ("演示创作者" if args.demo else "授权账号")
    if args.from_json:
        loaded = json.loads(Path(args.from_json).expanduser().read_text(encoding="utf-8"))
        if style == "creator":
            svg_text = render_creator_svg(loaded, title_user=user_label)
            card_title = "抖音创作者四象限战报"
        else:
            mirror_obj = loaded.get("mirror") if isinstance(loaded.get("mirror"), dict) else loaded
            svg_text = (
                render_receipt_svg(mirror_obj, tone=args.tone, title_user=user_label)
                if style == "receipt"
                else render_checkup_svg(mirror_obj, tone=args.tone, title_user=user_label)
            )
            card_title = "抖音算法体检报告"
    else:
        if style == "creator":
            rev = run_review(argparse.Namespace(demo=args.demo, count=20, track=False, csv="", json=True))
            svg_text = render_creator_svg(rev, title_user=user_label)
            card_title = "抖音创作者四象限战报"
        else:
            md_rep = run_mirror_digest(
                argparse.Namespace(
                    mode="mirror",
                    history_limit=60,
                    digest_topics=3,
                    topics="",
                    out="",
                    tz_offsets="",
                    no_cache=False,
                    anonymize=True,
                    json=True,
                    demo=args.demo,
                )
            )
            mirror_obj = md_rep["mirror"]
            svg_text = (
                render_receipt_svg(mirror_obj, tone=args.tone, title_user=user_label)
                if style == "receipt"
                else render_checkup_svg(mirror_obj, tone=args.tone, title_user=user_label)
            )
            card_title = "抖音算法体检报告"

    svg_path = out_base.with_suffix(".svg")
    html_path = out_base.with_suffix(".html")
    svg_path.write_text(svg_text, encoding="utf-8")
    html_path.write_text(_wrap_html(svg_text, card_title), encoding="utf-8")

    png_path_str = ""
    png_note = ""
    if args.png:
        png_path = out_base.with_suffix(".png")
        ok, png_note = _try_render_png_with_system_chrome(html_path, png_path)
        if ok:
            png_path_str = str(png_path)

    return {
        "mode": "demo" if args.demo else "live",
        "style": style,
        "tone": args.tone,
        "svg_path": str(svg_path),
        "html_path": str(html_path),
        "png_path": png_path_str,
        "png_note": png_note,
        "zero_pip_dependencies": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Zero-dependency 1080x1440 shareable card generator (checkup / receipt / creator)."
    )
    parser.add_argument("--style", choices=["checkup", "receipt", "creator"], default="checkup", help="Card template style")
    parser.add_argument("--tone", choices=["warm", "sharp"], default="warm", help="Copy tone for mirror cards")
    parser.add_argument("--name", default="", help="Display label on card (defaults to anonymized label)")
    parser.add_argument("--from-json", default="", help="Optional path to saved mirror_digest or works_review JSON")
    parser.add_argument("--out", default="", help="Output path prefix (writes .svg and .html)")
    parser.add_argument("--png", action="store_true", help="Also try exporting 1080x1440 PNG via local Chrome/Edge if installed")
    parser.add_argument("--json", action="store_true", help="Output JSON summary")
    parser.add_argument("--demo", action="store_true", help="Render offline demo share card immediately")
    args = parser.parse_args()

    try:
        res = run_card_studio(args)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"# 零依赖高清分享卡已生成（{res['style']}）\n")
            print(f"- **矢量 SVG (1080×1440)**：`{res['svg_path']}`")
            print(f"- **独立 HTML 预览**：`{res['html_path']}`")
            if res["png_path"]:
                print(f"- **PNG 成品**：`{res['png_path']}`")
            elif res["png_note"]:
                print(f"- **PNG 提示**：{res['png_note']}")
    except Exception as exc:
        print_error_and_exit(exc)


if __name__ == "__main__":
    main()
