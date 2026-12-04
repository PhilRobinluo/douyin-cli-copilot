#!/usr/bin/env python3
"""Shared utilities for douyin-cli-copilot (Python 3 stdlib only)."""

from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DATA_PATH = REPO_ROOT / "data" / "demo-sample.json"
REPO_SLUG = "PhilRobinluo/douyin-cli-copilot"
REPO_URL = f"https://github.com/{REPO_SLUG}"


class DouyinCLIError(RuntimeError):
    """Structured error raised when calling douyin-open-cli fails."""

    def __init__(self, message: str, log_id: str = "", code: str = "", raw: str = "") -> None:
        super().__init__(message)
        self.log_id = log_id
        self.code = code
        self.raw = raw


def resolve_cli_bin() -> Optional[str]:
    """Locate douyin-open-cli binary via env override, PATH, or standard user install dirs."""
    override = os.environ.get("DOUYIN_CLI_BIN", "").strip()
    if override:
        expanded = os.path.expanduser(override)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
        found = shutil.which(expanded)
        if found:
            return found

    in_path = shutil.which("douyin-open-cli")
    if in_path:
        return in_path

    candidates: List[Path] = [
        Path.home() / ".local" / "bin" / "douyin-open-cli",
        Path("/usr/local/bin/douyin-open-cli"),
        Path("/opt/homebrew/bin/douyin-open-cli"),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates.append(Path(local_app_data) / "douyin-open-cli" / "bin" / "douyin-open-cli.exe")

    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def parse_json_output(raw: str) -> Dict[str, Any]:
    """Tolerantly extract a JSON object from CLI stdout that may contain prefix/suffix notices."""
    text = (raw or "").strip()
    if not text:
        raise DouyinCLIError("CLI returned empty output.")

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    idx = 0
    while True:
        start = text.find("{", idx)
        if start == -1:
            break
        try:
            obj, _ = decoder.raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        idx = start + 1

    raise DouyinCLIError("Failed to parse JSON from CLI output.", raw=text[:500])


def run_cli(args: List[str], timeout: int = 35) -> Dict[str, Any]:
    """Execute douyin-open-cli with given arguments and return parsed JSON envelope."""
    cli_bin = resolve_cli_bin()
    if not cli_bin:
        raise DouyinCLIError(
            "douyin-open-cli not found in DOUYIN_CLI_BIN, PATH, or ~/.local/bin. "
            "Install the official Douyin Open CLI first, or pass --demo to try offline mode."
        )

    cmd = [cli_bin] + list(args)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise DouyinCLIError(
            f"CLI command timed out after {timeout}s: {' '.join(args)}",
            code="TIMEOUT",
        ) from exc
    except OSError as exc:
        raise DouyinCLIError(f"Failed to launch douyin-open-cli: {exc}", code="EXEC_ERROR") from exc

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    if stdout.strip():
        payload = parse_json_output(stdout)
    elif stderr.strip():
        try:
            payload = parse_json_output(stderr)
        except DouyinCLIError as exc:
            raise DouyinCLIError(
                f"CLI exited with code {proc.returncode}: {sanitize_text(stderr.strip()[:400])}",
                code=f"EXIT_{proc.returncode}",
                raw=stderr[:400],
            ) from exc
    else:
        raise DouyinCLIError(
            f"CLI exited with code {proc.returncode} and empty output.",
            code=f"EXIT_{proc.returncode}",
        )

    return payload


def unwrap_response(payload: Dict[str, Any], allow_comment_envelope: bool = False) -> Tuple[Dict[str, Any], str]:
    """Validate CLI response envelope and return (business_data_dict, log_id)."""
    if not isinstance(payload, dict):
        raise DouyinCLIError("Unexpected non-object JSON payload.")

    if payload.get("ok") is False:
        err = payload.get("error") or {}
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or "")
            msg = str(err.get("message") or err.get("msg") or "CLI returned ok=false")
            log_id = str(err.get("log_id") or "")
        else:
            code = ""
            msg = str(err)
            log_id = ""
        hint = ""
        if "AUTH_REQUIRED" in code or "AUTH" in code.upper():
            hint = " (Hint: run `douyin-open-cli auth status` or re-authenticate via `douyin-open-cli auth login --begin`.)"
        raise DouyinCLIError(f"{msg}{hint}", log_id=log_id, code=code)

    outer = payload.get("data")
    if not isinstance(outer, dict):
        return {}, ""

    # Comment endpoints wrap result under data.result
    if allow_comment_envelope and isinstance(outer.get("result"), dict):
        outer = outer["result"]

    log_id = str(outer.get("log_id") or "")
    err_no = outer.get("err_no")
    err_msg = str(outer.get("err_msg") or "")
    if isinstance(err_no, int) and err_no != 0:
        raise DouyinCLIError(
            f"Douyin API error (err_no={err_no}): {err_msg or 'unknown error'}",
            log_id=log_id,
            code=str(err_no),
        )

    inner = outer.get("data")
    if isinstance(inner, dict):
        return inner, log_id
    return outer, log_id


def load_demo_data() -> Dict[str, Any]:
    """Load the repository's 100% synthetic offline demo dataset."""
    if not DEMO_DATA_PATH.is_file():
        raise DouyinCLIError(f"Demo data file not found: {DEMO_DATA_PATH}")
    with DEMO_DATA_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def normalize_ts_to_sec(raw_ts: Any) -> int:
    """Convert Unix timestamps in seconds (10d), milliseconds (13d), or microseconds (16d) to seconds."""
    try:
        val = int(raw_ts)
    except (TypeError, ValueError):
        return 0
    if val <= 0:
        return 0
    if val > 10**14:  # microseconds
        return val // 1_000_000
    if val > 10**11:  # milliseconds
        return val // 1_000
    return val


def format_ts(ts_raw: Any, fmt: str = "%Y-%m-%d %H:%M") -> str:
    sec = normalize_ts_to_sec(ts_raw)
    if sec <= 0:
        return "-"
    try:
        return dt.datetime.fromtimestamp(sec).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        return "-"


def format_num(value: Any) -> str:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return "0"
    if n >= 100_000_000:
        return f"{n / 100_000_000:.2f}亿"
    if n >= 10_000:
        return f"{n / 10_000:.1f}w"
    return f"{n:,}"


def safe_ratio(numerator: float, denominator: float) -> float:
    if not denominator or denominator <= 0:
        return 0.0
    return float(numerator) / float(denominator)


def format_pct(ratio: float) -> str:
    return f"{ratio * 100:.1f}%"


def clean_one_line(text: str, max_len: int = 80) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(1, max_len - 1)] + "…"


def build_video_url(video_id: str, share_url: str = "") -> str:
    if share_url and share_url.startswith("http"):
        # Prefer clean canonical URL when share URL contains excessive tracking params
        if video_id and str(video_id).isdigit():
            return f"https://www.douyin.com/video/{video_id}"
        return share_url
    if video_id:
        return f"https://www.douyin.com/video/{video_id}"
    return ""


def _resolve_author_from_related(
    related_users: Any,
    video_id: str,
    owner_open_id: str,
) -> Dict[str, str]:
    """Match the true video author inside RelatedUserInfo using OpenUserId first."""
    if not isinstance(related_users, dict) or not related_users:
        return {"nickname": "未知作者", "open_id": owner_open_id, "signature": ""}

    fallback_same_item: Optional[Dict[str, str]] = None
    fallback_first: Optional[Dict[str, str]] = None

    for key, val in related_users.items():
        if not isinstance(val, dict):
            continue
        base = val.get("BaseInfo") if isinstance(val.get("BaseInfo"), dict) else val
        if not isinstance(base, dict):
            continue
        open_id = str(base.get("OpenId") or base.get("open_id") or "")
        nickname = str(base.get("Nickname") or base.get("nickname") or "").strip() or "未知作者"
        signature = str(base.get("Signature") or base.get("signature") or "").strip()
        cand = {"nickname": nickname, "open_id": open_id, "signature": signature}
        if fallback_first is None:
            fallback_first = cand
        if video_id and str(key).startswith(f"{video_id}."):
            if fallback_same_item is None:
                fallback_same_item = cand
        if owner_open_id and open_id == owner_open_id:
            return cand

    return fallback_same_item or fallback_first or {"nickname": "未知作者", "open_id": owner_open_id, "signature": ""}


def normalize_pack_item(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize ItemInfo + RelatedUserInfo structures returned by video/user/history endpoints."""
    item_info = entry.get("ItemInfo") if isinstance(entry.get("ItemInfo"), dict) else entry
    base = item_info.get("BaseInfo") if isinstance(item_info.get("BaseInfo"), dict) else {}
    stats = item_info.get("StatisticsInfo") if isinstance(item_info.get("StatisticsInfo"), dict) else {}
    share = item_info.get("ShareInfo") if isinstance(item_info.get("ShareInfo"), dict) else {}
    marker = item_info.get("MarkerInfo") if isinstance(item_info.get("MarkerInfo"), dict) else {}
    status = item_info.get("StatusInfo") if isinstance(item_info.get("StatusInfo"), dict) else {}

    vid = str(base.get("Id") or entry.get("aweme_id") or entry.get("video_id") or "")
    owner_open_id = str(base.get("OpenUserId") or "")
    desc = str(base.get("Desc") or "").strip()
    caption = str(base.get("Caption") or "").strip()
    item_title = str(base.get("ItemTitle") or "").strip()
    title = item_title or caption or desc or f"未命名作品({vid})"

    author = _resolve_author_from_related(entry.get("RelatedUserInfo"), vid, owner_open_id)
    share_url = str(share.get("Url") or "")

    return {
        "video_id": vid,
        "title": title,
        "desc": desc or caption or item_title,
        "caption": caption,
        "create_time": normalize_ts_to_sec(base.get("CreateTime")),
        "digg_count": int(stats.get("DiggCountI64") or stats.get("digg_count") or 0),
        "comment_count": int(stats.get("CommentCountI64") or stats.get("comment_count") or 0),
        "collect_count": int(stats.get("CollectCount") or stats.get("collect_count") or 0),
        "share_count": int(stats.get("ShareCountI64") or stats.get("share_count") or 0),
        "is_collected": bool(marker.get("IsCollected", False)),
        "is_digged": bool(status.get("IsUserDigged", False)),
        "share_url": build_video_url(vid, share_url),
        "author_name": author["nickname"],
        "author_open_id": author["open_id"] or owner_open_id,
        "author_signature": author["signature"],
    }


def normalize_search_item(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize one element of `search all` response. Skips non-video cards (e.g. live rooms)."""
    if not isinstance(entry, dict):
        return None
    aweme = entry.get("aweme_info")
    if not isinstance(aweme, dict):
        return None
    vid = str(aweme.get("aweme_id") or aweme.get("item_id") or "").strip()
    if not vid:
        return None
    author = aweme.get("author") if isinstance(aweme.get("author"), dict) else {}
    stats = aweme.get("statistics") if isinstance(aweme.get("statistics"), dict) else {}
    desc = str(aweme.get("desc") or "").strip()
    return {
        "type": entry.get("type"),
        "video_id": vid,
        "title": desc or f"未命名作品({vid})",
        "desc": desc,
        "create_time": normalize_ts_to_sec(aweme.get("create_time")),
        "digg_count": int(stats.get("digg_count") or 0),
        "comment_count": int(stats.get("comment_count") or 0),
        "collect_count": int(stats.get("collect_count") or 0),
        "share_count": int(stats.get("share_count") or 0),
        "share_url": build_video_url(vid),
        "author_name": str(author.get("nickname") or "未知作者").strip() or "未知作者",
        "author_open_id": str(author.get("open_id") or ""),
    }


def fetch_video_pack_batch(video_ids: List[str], batch_size: int = 20) -> Dict[str, Dict[str, Any]]:
    """Call `video get --data '{"VideoIds":[...]}'` in batches of <=20 and return normalized map."""
    results: Dict[str, Dict[str, Any]] = {}
    clean_ids = [int(v) for v in video_ids if str(v).isdigit() and int(v) > 0]
    for i in range(0, len(clean_ids), min(20, max(1, batch_size))):
        chunk = clean_ids[i : i + min(20, max(1, batch_size))]
        payload = run_cli(["video", "get", "--data", json.dumps({"VideoIds": chunk})])
        data, _ = unwrap_response(payload)
        video_info = data.get("VideoInfo") or {}
        if isinstance(video_info, dict):
            for k, entry in video_info.items():
                if isinstance(entry, dict):
                    norm = normalize_pack_item(entry)
                    vid = norm["video_id"] or str(k)
                    norm["video_id"] = vid
                    results[vid] = norm
    return results


def fetch_video_text(video_id: str) -> str:
    """Call `video text --video-id <ID>` and return high_quality_text (empty string if unavailable)."""
    payload = run_cli(["video", "text", "--video-id", str(video_id)])
    data, _ = unwrap_response(payload)
    return str(data.get("high_quality_text") or "").strip()


class _NoRedirectErrorHandler(urllib.request.HTTPRedirectHandler):
    """Capture redirect Location header while following up to a few hops cleanly."""


def extract_video_id(raw_input: str, allow_network: bool = True) -> str:
    """Extract numeric Douyin video ID from a numeric ID, canonical URL, or share text containing short link."""
    text = (raw_input or "").strip()
    if not text:
        raise DouyinCLIError("Empty video input. Provide a Douyin URL, share text, or numeric video ID.")

    # Direct numeric ID
    if re.fullmatch(r"\d{15,22}", text):
        return text

    # Direct patterns in URL / query string
    patterns = [
        r"(?:video|note|slides)/(\d{15,22})",
        r"(?:modal_id|item_id|aweme_id)=(\d{15,22})",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1)

    # Short link resolution (e.g. https://v.douyin.com/xxxxx/)
    url_match = re.search(r"https?://[^\s\"'<>]+", text)
    if url_match and allow_network:
        url = url_match.group(0).rstrip(".,;!?）)】》」")
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                final_url = resp.geturl()
                for pat in patterns:
                    m = re.search(pat, final_url)
                    if m:
                        return m.group(1)
        except urllib.error.HTTPError as exc:
            loc = exc.headers.get("Location", "") if exc.headers else ""
            for pat in patterns:
                m = re.search(pat, loc)
                if m:
                    return m.group(1)
            raise DouyinCLIError(f"Failed to resolve short link ({exc.code}): {url}") from exc
        except urllib.error.URLError as exc:
            raise DouyinCLIError(f"Network error resolving short link: {exc.reason}") from exc

    # Fallback: any 17-20 digit standalone number inside share text
    fallback = re.search(r"\b(\d{17,20})\b", text)
    if fallback:
        return fallback.group(1)

    raise DouyinCLIError(
        "Could not extract a numeric Douyin video ID from input. "
        "Pass a 19-digit video ID, standard https://www.douyin.com/video/<id> URL, or v.douyin.com share text."
    )


class Anonymizer:
    """Deterministically anonymize creator nicknames and commenter handles in reports."""

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled
        self._author_map: Dict[str, str] = {}
        self._commenter_map: Dict[str, str] = {}

    def author(self, name: str) -> str:
        clean = (name or "").strip() or "未知作者"
        if not self.enabled:
            return clean
        if clean not in self._author_map:
            idx = len(self._author_map)
            label = f"创作者{chr(ord('A') + idx)}" if idx < 26 else f"创作者{idx + 1}"
            self._author_map[clean] = label
        return self._author_map[clean]

    def commenter(self, name: str) -> str:
        clean = (name or "").strip() or "匿名读者"
        if not self.enabled:
            return clean
        if clean not in self._commenter_map:
            idx = len(self._commenter_map) + 1
            self._commenter_map[clean] = f"读者{idx:02d}"
        return self._commenter_map[clean]


def sanitize_text(text: str) -> str:
    """Strip local home paths, OS username, tokens, cookies, open_ids, and secrets before sharing."""
    if not text:
        return ""
    out = str(text)

    # 1. Strip dynamic current user home path and username
    home = str(Path.home())
    if home and len(home) > 1:
        out = out.replace(home, "~")
        out = out.replace(home.replace("\\", "/"), "~")

    # 2. Strip generic macOS / Linux / Windows home paths
    _mac_home_re = "/" + "Users" + r"/[^/\s\"'<>:]+"
    _lin_home_re = "/" + "home" + r"/[^/\s\"'<>:]+"
    _win_home_re = r"[A-Za-z]:\\" + "Users" + r"\\[^\\\s\"'<>:]+"
    _win_slash_re = r"[A-Za-z]:/" + "Users" + r"/[^/\s\"'<>:]+"
    out = re.sub(_mac_home_re, "~", out)
    out = re.sub(_lin_home_re, "~", out)
    out = re.sub(_win_home_re, "~", out)
    out = re.sub(_win_slash_re, "~", out)

    # 3. Strip current OS username if standalone token (avoid masking short 1-2 char names)
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    if user and len(user) >= 4:
        out = re.sub(rf"\b{re.escape(user)}\b", "<USER>", out, flags=re.IGNORECASE)

    # 4. Strip Douyin sec_uid / open_id / UUID tokens / API keys / Cookies
    out = re.sub(r"MS4wLjABAAAA[A-Za-z0-9_\-]{12,}", "<REDACTED_SEC_UID>", out)
    out = re.sub(
        r"((?:open_id|OpenId|OpenUid|open_uid|client_secret|access_token|refresh_token|authorization|cookie|token|api_key|secret)[\"'\s:=]+)([^\s,\"'}{;\].]{6,})",
        r"\1<REDACTED>",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\bBearer\s+[A-Za-z0-9._\-]{8,}", "Bearer <REDACTED>", out, flags=re.IGNORECASE)
    out = re.sub(r"\b(?:sk|pk|ghp|gho|ghu|ghs|ghr|xoxb|xoxp)-[A-Za-z0-9_\-]{10,}\b", "<REDACTED_KEY>", out)
    out = re.sub(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        "<REDACTED_UUID>",
        out,
        flags=re.IGNORECASE,
    )
    # Strip email addresses and 11-digit mainland mobile numbers
    out = re.sub(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", "<REDACTED_EMAIL>", out)
    out = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "<REDACTED_PHONE>", out)

    return out


def extract_hashtags_and_terms(texts: Iterable[str]) -> List[Tuple[str, int]]:
    """Extract high-signal hashtags and topic keywords from Chinese/English video descriptions."""
    stopwords = {
        "抖音", "抖加", "视频", "今日", "今天", "每天", "分享", "推荐", "教程", "干货",
        "日常", "记录", "生活", "大家", "真的", "怎么", "什么", "一个", "这个", "那个",
        "为什么", "如何", "可以", "还是", "就是", "不是", "已经", "我们", "你们", "他们",
        "热门", "上热门", "流量", "创作", "灵感", "原创", "合集", "系列", "最新", "必看",
        "douyin", "video", "http", "https", "www", "com",
    }
    counts: Dict[str, int] = {}
    canonical: Dict[str, str] = {}

    def _add(raw_term: str, weight: int) -> None:
        key_l = raw_term.lower()
        if key_l in stopwords:
            return
        if key_l not in canonical:
            canonical[key_l] = raw_term
        counts[key_l] = counts.get(key_l, 0) + weight

    for text in texts:
        if not text:
            continue
        # Prioritize explicit #hashtags
        for tag in re.findall(r"#([\u4e00-\u9fffA-Za-z0-9_\-]{2,18})", text):
            norm = tag.strip()
            _add(norm, 3)

        # Extract meaningful English/alphanumeric terms (e.g. CLI, Python, Notion, AI)
        for token in re.findall(r"\b[A-Za-z][A-Za-z0-9+\-]{1,15}\b", text):
            display = token.upper() if len(token) <= 3 else token
            _add(display, 2)

        # Extract short Chinese phrases split by punctuation
        cleaned = re.sub(r"#[\u4e00-\u9fffA-Za-z0-9_\-]+", " ", text)
        for seg in re.findall(r"[\u4e00-\u9fff]{2,6}", cleaned):
            if len(seg) <= 5:
                _add(seg, 1)

    ranked = sorted(
        ((canonical[k], v) for k, v in counts.items()),
        key=lambda kv: (-kv[1], kv[0]),
    )
    return ranked


def print_error_and_exit(exc: Exception, exit_code: int = 1) -> None:
    if isinstance(exc, DouyinCLIError):
        msg = f"[ERROR] {exc}"
        if exc.log_id:
            msg += f" (LogID: {exc.log_id})"
        print(msg, file=sys.stderr)
    else:
        print(f"[ERROR] {exc}", file=sys.stderr)
    sys.exit(exit_code)
