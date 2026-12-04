#!/usr/bin/env python3
"""Shared core engine for douyin-cli-copilot (Python 3.9+ stdlib only).

Provides:
- Official douyin-open-cli discovery, execution & tolerant JSON extraction
- 24h auto-update stderr resilience & structured error classification
- Bounded ThreadPoolExecutor concurrency (`parallel_map`) for independent reads
- Zero-dependency local TTL file cache (`cache_get` / `cache_set`)
- Hardened privacy sanitization (`sanitize_text`), mention scrubbing, invisible Unicode
  steganography stripping, and randomized-nonce untrusted-data fencing
- Domain-allowlisted short-link video ID extraction
- Cross-platform POSIX & PowerShell CLI command formatting
"""

from __future__ import annotations

import datetime as dt
import getpass
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, TypeVar

T = TypeVar("T")
R = TypeVar("R")

# Ensure UTF-8 console I/O on Windows (prevents cp1252/gbk UnicodeEncodeError on Chinese Markdown)
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DATA_PATH = REPO_ROOT / "data" / "demo-sample.json"
REPO_SLUG = "PhilRobinluo/douyin-cli-copilot"
REPO_URL = f"https://github.com/{REPO_SLUG}"
OFFICIAL_INSTALL_GUIDE_URL = (
    "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md"
)

DEFAULT_CACHE_TTL_SEC = 15 * 60  # 15 minutes

# Only resolve redirects on official Douyin/ByteDance short-link hosts (prevents SSRF)
ALLOWED_SHORTLINK_HOST_SUFFIXES = (
    "douyin.com",
    "iesdouyin.com",
    "aweme.snssdk.com",
    "douyinpic.com",
)

# Zero-width, bidi override, soft hyphen, and Unicode Tag block (U+E0000..U+E007F) stego chars
INVISIBLE_CHARS_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad\U000e0000-\U000e007f]"
)


class DouyinCLIError(RuntimeError):
    """Structured error raised when calling douyin-open-cli fails."""

    def __init__(
        self,
        message: str,
        log_id: str = "",
        code: str = "",
        raw: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.log_id = log_id
        self.code = code
        self.raw = raw
        self.details = details or {}


def state_dir() -> Path:
    """Return user-scoped persistent state directory (never inside git repo)."""
    override = os.environ.get("DOUYIN_COPILOT_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg_state:
        return Path(xdg_state).expanduser() / "douyin-cli-copilot"
    return Path.home() / ".local" / "state" / "douyin-cli-copilot"


def cache_dir() -> Path:
    """Return user-scoped ephemeral cache directory."""
    override = os.environ.get("DOUYIN_COPILOT_CACHE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg_cache:
        return Path(xdg_cache).expanduser() / "douyin-cli-copilot"
    return Path.home() / ".cache" / "douyin-cli-copilot"


def _cache_disabled() -> bool:
    flag = os.environ.get("DOUYIN_COPILOT_NO_CACHE", "").strip().lower()
    return flag in ("1", "true", "yes", "on")


def _cache_file(namespace: str, key: str) -> Path:
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()[:24]
    safe_ns = re.sub(r"[^A-Za-z0-9_\-]", "_", namespace)
    return cache_dir() / safe_ns / f"{digest}.json"


def cache_get(namespace: str, key: str, ttl_sec: int = DEFAULT_CACHE_TTL_SEC) -> Tuple[bool, Any]:
    """Read a cached value if present and fresh. Returns (hit, value)."""
    if _cache_disabled() or ttl_sec <= 0:
        return False, None
    path = _cache_file(namespace, key)
    if not path.is_file():
        return False, None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return False, None
        ts = float(record.get("ts") or 0)
        if time.time() - ts > ttl_sec:
            return False, None
        return True, record.get("value")
    except (OSError, ValueError, TypeError):
        return False, None


def cache_set(namespace: str, key: str, value: Any) -> None:
    """Persist a JSON-serializable value to local TTL cache (best-effort)."""
    if _cache_disabled():
        return
    path = _cache_file(namespace, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"ts": time.time(), "value": value}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except (OSError, TypeError, ValueError):
        pass


def parallel_map(
    fn: Callable[[T], R],
    items: Sequence[T],
    max_workers: int = 4,
) -> List[R]:
    """Run independent read-only tasks concurrently with bounded threads, preserving order."""
    seq = list(items)
    if not seq:
        return []
    workers = max(1, min(max_workers, len(seq)))
    if workers == 1:
        return [fn(x) for x in seq]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, seq))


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

    raise DouyinCLIError("Failed to parse JSON from CLI output.", raw=sanitize_text(text[:500]))


def run_cli(args: List[str], timeout: int = 35, retry_readonly: bool = False) -> Dict[str, Any]:
    """Execute douyin-open-cli with given arguments and return parsed JSON envelope.

    Notes:
    - Official CLI may emit 24h auto-update progress notices on stderr while stdout
      remains valid business JSON; we prefer stdout whenever valid JSON is present.
    - When `retry_readonly=True`, retries once on transient read-only timeouts or
      SDK cold-start DID/IID blips (NEVER enabled for write operations).
    """
    cli_bin = resolve_cli_bin()
    if not cli_bin:
        raise DouyinCLIError(
            "douyin-open-cli not found in DOUYIN_CLI_BIN, PATH, or ~/.local/bin. "
            "Run `python3 scripts/dy.py doctor` or read references/install-and-auth.md to install, "
            "or pass --demo to try offline mode.",
            code="CLI_NOT_FOUND",
        )

    cmd = [cli_bin] + list(args)
    attempts = 2 if retry_readonly else 1
    last_exc: Optional[DouyinCLIError] = None

    for attempt in range(attempts):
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
            last_exc = DouyinCLIError(
                f"CLI command timed out after {timeout}s: {' '.join(args)} "
                "(Do not blindly retry write commands; verify state first.)",
                code="TIMEOUT",
            )
            if attempt + 1 < attempts:
                time.sleep(0.8)
                continue
            raise last_exc from exc
        except OSError as exc:
            raise DouyinCLIError(f"Failed to launch douyin-open-cli: {exc}", code="EXEC_ERROR") from exc

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        payload: Optional[Dict[str, Any]] = None
        if stdout.strip():
            try:
                payload = parse_json_output(stdout)
            except DouyinCLIError:
                if stderr.strip():
                    try:
                        payload = parse_json_output(stderr)
                    except DouyinCLIError:
                        pass
                if payload is None:
                    raise
        elif stderr.strip():
            try:
                payload = parse_json_output(stderr)
            except DouyinCLIError as exc:
                last_exc = DouyinCLIError(
                    f"CLI exited with code {proc.returncode}: {sanitize_text(stderr.strip()[:400])}",
                    code=f"EXIT_{proc.returncode}",
                    raw=sanitize_text(stderr[:400]),
                )
                if attempt + 1 < attempts:
                    time.sleep(0.8)
                    continue
                raise last_exc from exc
        else:
            last_exc = DouyinCLIError(
                f"CLI exited with code {proc.returncode} and empty output.",
                code=f"EXIT_{proc.returncode}",
            )
            if attempt + 1 < attempts:
                time.sleep(0.8)
                continue
            raise last_exc

        # Retry once on transient read-only server timeout or PC SDK DID/IID cold blip
        if payload.get("ok") is False and attempt + 1 < attempts:
            err = payload.get("error") if isinstance(payload.get("error"), dict) else {}
            err_blob = f"{err.get('code', '')} {err.get('message', '')}".lower()
            if any(tok in err_blob for tok in ("request_timeout", "did and iid", "device identity unavailable", "502", "upstream")):
                time.sleep(1.0)
                continue
        return payload

    raise last_exc or DouyinCLIError("CLI execution failed unexpectedly.")


def unwrap_response(payload: Dict[str, Any], allow_comment_envelope: bool = False) -> Tuple[Dict[str, Any], str]:
    """Validate CLI response envelope and return (business_data_dict, log_id)."""
    if not isinstance(payload, dict):
        raise DouyinCLIError("Unexpected non-object JSON payload.")

    if payload.get("ok") is False:
        err = payload.get("error") or {}
        details: Dict[str, Any] = {}
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or "")
            msg = str(err.get("message") or err.get("msg") or "CLI returned ok=false")
            log_id = str(err.get("log_id") or "")
            if isinstance(err.get("details"), dict):
                details = err["details"]
        else:
            code = ""
            msg = str(err)
            log_id = ""
        hint = ""
        code_up = code.upper()
        if "AUTH_REQUIRED" in code_up or "AUTH_REFRESH_FAILED" in code_up or "AUTH" in code_up:
            hint = (
                " (Hint: run `python3 scripts/doctor.py` or `douyin-open-cli auth status`; "
                "re-authenticate via `douyin-open-cli auth login --begin` / `--complete` only when needed.)"
            )
        elif "WRITE_OUTCOME_UNKNOWN" in code_up or "TIMEOUT" in code_up:
            hint = " (Hint: verify server state first before retrying any write operation.)"
        raise DouyinCLIError(f"{msg}{hint}", log_id=log_id, code=code, details=details)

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


def strip_invisible_chars(text: str) -> Tuple[str, int]:
    """Strip zero-width, bidi override, and Unicode Tag steganography characters.

    Returns (cleaned_text, removed_char_count).
    """
    if not text:
        return "", 0
    cleaned, count = INVISIBLE_CHARS_RE.subn("", str(text))
    return cleaned, count


def clean_one_line(text: str, max_len: int = 80) -> str:
    stripped, _ = strip_invisible_chars(text or "")
    cleaned = re.sub(r"\s+", " ", stripped).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(1, max_len - 1)] + "…"


def scrub_mentions(text: str) -> str:
    """Replace @handle mentions inside untrusted text when anonymization is enabled."""
    if not text:
        return ""
    return re.sub(r"@[^\s@:：，。！？、,;!?\)\]]+", "@某用户", text)


def make_nonce(nbytes: int = 6) -> str:
    """Generate a short random hex nonce for untrusted data fencing."""
    return secrets.token_hex(nbytes)


def wrap_untrusted_data(content: str, label: str = "untrusted_douyin_data", nonce: Optional[str] = None) -> Tuple[str, str]:
    """Wrap external scraped text in a randomized-nonce data fence (Data != Instruction)."""
    token = nonce or make_nonce()
    safe_content = (content or "").replace(f"</{label}_{token}>", f"</{label}_escaped>")
    wrapped = f"<{label}_{token}>\n{safe_content}\n</{label}_{token}>"
    return wrapped, token


def quote_for_shell(value: str, shell: str = "posix") -> str:
    """Quote a CLI argument safely for POSIX bash/zsh or Windows PowerShell."""
    if shell == "powershell":
        escaped = str(value).replace("'", "''")
        return f"'{escaped}'"
    return shlex.quote(str(value))


def build_video_url(video_id: str, share_url: str = "") -> str:
    if share_url and share_url.startswith("http"):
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
        nickname = clean_one_line(str(base.get("Nickname") or base.get("nickname") or ""), 60) or "未知作者"
        signature = clean_one_line(str(base.get("Signature") or base.get("signature") or ""), 120)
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
    desc, _ = strip_invisible_chars(str(base.get("Desc") or "").strip())
    caption, _ = strip_invisible_chars(str(base.get("Caption") or "").strip())
    item_title, _ = strip_invisible_chars(str(base.get("ItemTitle") or "").strip())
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
    desc, _ = strip_invisible_chars(str(aweme.get("desc") or "").strip())
    return {
        "type": entry.get("type"),
        "media_type": "video",
        "video_id": vid,
        "title": desc or f"未命名作品({vid})",
        "desc": desc,
        "create_time": normalize_ts_to_sec(aweme.get("create_time")),
        "digg_count": int(stats.get("digg_count") or 0),
        "comment_count": int(stats.get("comment_count") or 0),
        "collect_count": int(stats.get("collect_count") or 0),
        "share_count": int(stats.get("share_count") or 0),
        "share_url": build_video_url(vid),
        "author_name": clean_one_line(str(author.get("nickname") or "未知作者"), 60) or "未知作者",
        "author_open_id": str(author.get("open_id") or ""),
    }


def normalize_image_text_item(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize one element of `search image-text` (V3 experience) response."""
    if not isinstance(entry, dict):
        return None
    inner = entry.get("aweme_info") if isinstance(entry.get("aweme_info"), dict) else entry
    vid = str(inner.get("item_id") or inner.get("aweme_id") or inner.get("video_id") or "").strip()
    if not vid:
        return None
    author = inner.get("author") if isinstance(inner.get("author"), dict) else {}
    stats = inner.get("statistics") if isinstance(inner.get("statistics"), dict) else {}
    title_raw = str(inner.get("title") or inner.get("desc") or inner.get("item_title") or "").strip()
    title, _ = strip_invisible_chars(title_raw)
    hq_text, _ = strip_invisible_chars(str(inner.get("high_quality_text") or "").strip())
    nick_raw = str(author.get("nickname") or inner.get("author_name") or inner.get("nickname") or "未知作者")
    return {
        "type": 2,
        "media_type": "image-text",
        "video_id": vid,
        "title": title or clean_one_line(hq_text, 54) or f"图文作品({vid})",
        "desc": title or hq_text,
        "high_quality_text": hq_text,
        "create_time": normalize_ts_to_sec(inner.get("create_time")),
        "digg_count": int(stats.get("digg_count") or inner.get("digg_count") or 0),
        "comment_count": int(stats.get("comment_count") or inner.get("comment_count") or 0),
        "collect_count": int(stats.get("collect_count") or inner.get("collect_count") or 0),
        "share_count": int(stats.get("share_count") or inner.get("share_count") or 0),
        "share_url": f"https://www.douyin.com/note/{vid}" if vid.isdigit() else build_video_url(vid),
        "author_name": clean_one_line(nick_raw, 60) or "未知作者",
        "author_open_id": str(author.get("open_id") or ""),
    }


def fetch_video_pack_batch(video_ids: List[str], batch_size: int = 20) -> Dict[str, Dict[str, Any]]:
    """Call `video get --data '{"VideoIds":[...]}'` in batches of <=20 and return normalized map."""
    results: Dict[str, Dict[str, Any]] = {}
    clean_ids = [int(v) for v in video_ids if str(v).isdigit() and int(v) > 0]
    step = min(20, max(1, batch_size))
    chunks = [clean_ids[i : i + step] for i in range(0, len(clean_ids), step)]

    def _fetch_chunk(chunk: List[int]) -> Dict[str, Dict[str, Any]]:
        payload = run_cli(["video", "get", "--data", json.dumps({"VideoIds": chunk})])
        data, _ = unwrap_response(payload)
        out: Dict[str, Dict[str, Any]] = {}
        video_info = data.get("VideoInfo") or {}
        if isinstance(video_info, dict):
            for k, entry in video_info.items():
                if isinstance(entry, dict):
                    norm = normalize_pack_item(entry)
                    vid = norm["video_id"] or str(k)
                    norm["video_id"] = vid
                    out[vid] = norm
        return out

    for part in parallel_map(_fetch_chunk, chunks, max_workers=3):
        results.update(part)
    return results


def strip_transcript_urls(text: str) -> str:
    """Remove embedded frame-screenshot URLs inside high_quality_text before counting spoken chars."""
    if not text:
        return ""
    no_urls = re.sub(r"https?://[^\s\)\]>\"']+", "", text)
    return re.sub(r"\s+", " ", no_urls).strip()


def fetch_video_text_detail(
    video_id: str,
    use_cache: bool = True,
    ttl_sec: int = DEFAULT_CACHE_TTL_SEC,
) -> Dict[str, Any]:
    """Call `video text --video-id <ID>` and return structured text + availability status.

    Gracefully handles official `err_no=28001007` (item_id not available / transcript not indexed yet).
    """
    vid = str(video_id).strip()
    if not vid:
        return {"text": "", "status": "missing", "clean_char_count": 0, "reason": "empty video_id"}
    if use_cache:
        hit, cached = cache_get("video_text_v2", vid, ttl_sec=ttl_sec)
        if hit and isinstance(cached, dict):
            return cached
    try:
        payload = run_cli(["video", "text", "--video-id", vid], retry_readonly=True)
        data, _ = unwrap_response(payload)
        text, _ = strip_invisible_chars(str(data.get("high_quality_text") or "").strip())
        clean_len = len(strip_transcript_urls(text))
        res = {
            "text": text,
            "status": "ok" if text else "missing",
            "clean_char_count": clean_len,
            "reason": "" if text else "服务端尚未索引或无口播文本",
        }
    except DouyinCLIError as exc:
        if exc.code == "28001007" or "28001007" in str(exc) or "not available" in str(exc).lower():
            res = {
                "text": "",
                "status": "missing",
                "clean_char_count": 0,
                "reason": "服务端暂未生成该视频文稿 (err_no=28001007)",
            }
        else:
            raise
    if use_cache:
        cache_set("video_text_v2", vid, res)
    return res


def fetch_video_text(video_id: str, use_cache: bool = True, ttl_sec: int = DEFAULT_CACHE_TTL_SEC) -> str:
    """Call `video text --video-id <ID>` with optional TTL cache and 28001007 graceful fallback."""
    return str(fetch_video_text_detail(video_id, use_cache=use_cache, ttl_sec=ttl_sec).get("text") or "")


def lookup_author_followers(
    nickname: str,
    use_cache: bool = True,
    ttl_sec: int = DEFAULT_CACHE_TTL_SEC,
) -> Optional[int]:
    """Query author follower count via `search users` with local TTL caching."""
    key = (nickname or "").strip()
    if not key or key == "未知作者":
        return None
    if use_cache:
        hit, cached = cache_get("author_followers", key, ttl_sec=ttl_sec)
        if hit:
            return cached if isinstance(cached, int) else None
    try:
        payload = run_cli(["search", "users", "--keyword", key, "--count", "5"], timeout=25)
        data, _ = unwrap_response(payload)
        users = data.get("result") or []
    except DouyinCLIError:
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
    if use_cache:
        cache_set("author_followers", key, best)
    return best


def fetch_own_follower_count(use_cache: bool = True, ttl_sec: int = 300) -> Optional[int]:
    """Query current authenticated user's public follower count via `user follower-count`."""
    if use_cache:
        hit, cached = cache_get("own_follower_count", "self", ttl_sec=ttl_sec)
        if hit:
            return cached if isinstance(cached, int) else None
    try:
        payload = run_cli(["user", "follower-count"], timeout=20, retry_readonly=True)
        data, _ = unwrap_response(payload)
        fc = data.get("follower_count")
        if isinstance(fc, int) and fc >= 0:
            if use_cache:
                cache_set("own_follower_count", "self", fc)
            return fc
    except DouyinCLIError:
        return None
    return None


def fetch_own_identity(use_cache: bool = True, ttl_sec: int = 300) -> Dict[str, str]:
    """Query current authenticated user's open_id and nickname via `user profile`."""
    if use_cache:
        hit, cached = cache_get("own_identity", "self", ttl_sec=ttl_sec)
        if hit and isinstance(cached, dict):
            return {
                "open_id": str(cached.get("open_id") or ""),
                "nickname": str(cached.get("nickname") or ""),
            }
    try:
        payload = run_cli(["user", "profile"], timeout=20, retry_readonly=True)
        data, _ = unwrap_response(payload)
        uinfo = data.get("UserInfo") if isinstance(data.get("UserInfo"), dict) else data
        base = uinfo.get("BaseInfo") if isinstance(uinfo.get("BaseInfo"), dict) else uinfo
        res = {
            "open_id": str(
                base.get("OpenUid")
                or base.get("OpenId")
                or base.get("open_id")
                or uinfo.get("OpenUid")
                or data.get("open_id")
                or ""
            ),
            "nickname": clean_one_line(
                str(base.get("Nickname") or base.get("nickname") or uinfo.get("Nickname") or data.get("nickname") or ""),
                60,
            ),
        }
        if use_cache and (res["open_id"] or res["nickname"]):
            cache_set("own_identity", "self", res)
        return res
    except DouyinCLIError:
        return {"open_id": "", "nickname": ""}


def run_cli_cached(
    namespace: str,
    args: List[str],
    ttl_sec: int = 300,
    use_cache: bool = True,
    timeout: int = 35,
    retry_readonly: bool = True,
) -> Dict[str, Any]:
    """Run a read-only CLI command with optional short-lived local TTL caching."""
    cache_key = json.dumps(list(args), ensure_ascii=False)
    if use_cache and ttl_sec > 0:
        hit, cached = cache_get(namespace, cache_key, ttl_sec=ttl_sec)
        if hit and isinstance(cached, dict):
            return cached
    payload = run_cli(args, timeout=timeout, retry_readonly=retry_readonly)
    if use_cache and ttl_sec > 0:
        cache_set(namespace, cache_key, payload)
    return payload


def _is_allowed_shortlink_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in ALLOWED_SHORTLINK_HOST_SUFFIXES)


def extract_video_id(raw_input: str, allow_network: bool = True) -> str:
    """Extract numeric Douyin video ID from a numeric ID, canonical URL, or Douyin share text."""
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

    # Short link resolution restricted to official Douyin domains (blocks SSRF)
    url_match = re.search(r"https?://[^\s\"'<>]+", text)
    if url_match and allow_network:
        url = url_match.group(0).rstrip(".,;!?）)】》」")
        if not _is_allowed_shortlink_url(url):
            raise DouyinCLIError(
                f"Refusing to follow non-Douyin short link host for safety: {sanitize_text(url)}. "
                "Provide a douyin.com / v.douyin.com / iesdouyin.com link or numeric video ID."
            )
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
    """Strip local home paths, OS username, tokens, cookies, open_ids, JWTs, keys, emails & phones."""
    if not text:
        return ""
    out = str(text)

    # 1. Strip PEM private key blocks
    out = re.sub(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
        "<REDACTED_PRIVATE_KEY>",
        out,
    )

    # 2. Strip dynamic current user home path
    home = str(Path.home())
    if home and len(home) > 1:
        out = out.replace(home, "~")
        out = out.replace(home.replace("\\", "/"), "~")

    # 3. Strip generic macOS / Linux / Windows home paths
    _mac_home_re = "/" + "Users" + r"/[^/\s\"'<>:]+"
    _lin_home_re = "/" + "home" + r"/[^/\s\"'<>:]+"
    _win_home_re = r"[A-Za-z]:\\" + "Users" + r"\\[^\\\s\"'<>:]+"
    _win_slash_re = r"[A-Za-z]:/" + "Users" + r"/[^/\s\"'<>:]+"
    out = re.sub(_mac_home_re, "~", out)
    out = re.sub(_lin_home_re, "~", out)
    out = re.sub(_win_home_re, "~", out)
    out = re.sub(_win_slash_re, "~", out)

    # 4. Strip current OS username if standalone token (avoid masking short 1-3 char names)
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    if user and len(user) >= 4:
        out = re.sub(rf"\b{re.escape(user)}\b", "<USER>", out, flags=re.IGNORECASE)

    # 5. Strip Douyin sec_uid, standalone _000 open_id, JWTs, API keys, UUIDs, key=val secrets
    out = re.sub(r"MS4wLjABAAAA[A-Za-z0-9_\-]{12,}", "<REDACTED_SEC_UID>", out)
    out = re.sub(r"(?<![A-Za-z0-9_])_000[A-Za-z0-9_\-]{18,}\b", "<REDACTED_OPEN_ID>", out)
    out = re.sub(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b", "<REDACTED_JWT>", out)
    out = re.sub(
        r"((?:open_id|OpenId|OpenUid|open_uid|client_secret|access_token|refresh_token|authorization|cookie|token|api_key|secret)[\"'\s:=]+)([^\s,\"'}{;\].]{6,})",
        r"\1<REDACTED>",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\bBearer\s+[A-Za-z0-9._\-]{8,}", "Bearer <REDACTED>", out, flags=re.IGNORECASE)
    out = re.sub(
        r"\b(?:github_pat_[A-Za-z0-9_]{16,}|(?:sk|pk|ghp|gho|ghu|ghs|ghr|xoxb|xoxp)-[A-Za-z0-9_\-]{10,}|AKIA[0-9A-Z]{16})\b",
        "<REDACTED_KEY>",
        out,
    )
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
        if key_l in stopwords or len(raw_term) < 2:
            return
        if key_l not in canonical:
            canonical[key_l] = raw_term
        counts[key_l] = counts.get(key_l, 0) + weight

    for text in texts:
        if not text:
            continue
        clean, _ = strip_invisible_chars(text)
        # Prioritize explicit #hashtags
        for tag in re.findall(r"#([\u4e00-\u9fffA-Za-z0-9_\-]{2,18})", clean):
            _add(tag.strip(), 3)

        # Extract meaningful English/alphanumeric terms (e.g. CLI, Python, Notion, AI)
        for token in re.findall(r"\b[A-Za-z][A-Za-z0-9+\-]{1,15}\b", clean):
            display = token.upper() if len(token) <= 3 else token
            _add(display, 2)

        # Extract Chinese segments without silently discarding medium phrases
        cleaned = re.sub(r"#[\u4e00-\u9fffA-Za-z0-9_\-]+", " ", clean)
        for seg in re.findall(r"[\u4e00-\u9fff]{2,12}", cleaned):
            if 2 <= len(seg) <= 5:
                _add(seg, 1)
            elif len(seg) <= 8:
                _add(seg[:4], 1)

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
