#!/usr/bin/env python3
"""BlueBubbles bridge CLI for the 8thlyr.imessage Omarchy shell plugin.

Reads credentials strictly from local config (~/.config/omarchy-imessage/config.json,
mode 0600, or OMARCHY_IMESSAGE_* env vars) so passwords never enter QML, process
argv, or Qt Image URLs. All subcommands emit bounded JSON to stdout.
"""
from __future__ import annotations

import atexit
import fcntl
import http.client
import json
import os
import re
import select
import socket
import sys
import threading
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

TYPE_CHECKING = False
if TYPE_CHECKING:
    import argparse
    from typing import Any, Callable, Iterator

PLUGIN_ID = "8thlyr.imessage"
DEFAULT_BB_URL = "http://127.0.0.1:1234"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "omarchy-imessage"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state")) / "omarchy-imessage"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "omarchy-imessage"

CONFIG_FILE = CONFIG_DIR / "config.json"
ALIASES_FILE = CONFIG_DIR / "aliases.json"
IMPORTED_CONTACTS_FILE = CONFIG_DIR / "imported-contacts.json"
SEEN_FILE = STATE_DIR / "seen.json"
NOTIFIED_FILE = STATE_DIR / "notified.json"
PREFS_FILE = STATE_DIR / "prefs.json"
CONTACTS_CACHE_FILE = CACHE_DIR / "contacts.json"
ATTACHMENTS_DIR = CACHE_DIR / "attachments"
CLIPBOARD_DIR = CACHE_DIR / "clipboard"

CONTACTS_TTL_SEC = 3600
CONTACTS_FAIL_BACKOFF_SEC = 300
CONTACTS_TIMEOUT_SEC = 5
CHAT_QUERY_TIMEOUT_SEC = 10
NOTIFY_PHASE_BUDGET_SEC = 4.0
NOTIFY_DETAIL_TIMEOUT_SEC = 2.0
NOTIFY_THUMB_TIMEOUT_SEC = 1.0
MAX_ATTACHMENT_CACHE_FILES = 240
MAX_ATTACHMENT_CACHE_BYTES = 512 * 1024 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_THUMB_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_VCARD_BYTES = 20 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
HTTP_TIMEOUT_SEC = 15
UPLOAD_TIMEOUT_SEC = 120
DOWNLOAD_TIMEOUT_SEC = 60

IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/bmp": ".bmp",
}

EXTRA_MIMES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".webp": "image/webp",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".flac": "audio/flac",
    ".pdf": "application/pdf",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".toml": "application/toml",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".log": "text/plain",
}

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".heif", ".bmp")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".3gp", ".ogv")
AUDIO_EXTS = (".m4a", ".mp3", ".wav", ".ogg", ".opus", ".flac", ".aac", ".caf")
DOC_EXTS = (
    ".md", ".markdown", ".txt", ".pdf", ".doc", ".docx", ".rtf",
    ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".xml",
    ".html", ".htm", ".log", ".org", ".rst", ".tex", ".xls", ".xlsx",
    ".ppt", ".pptx",
)

ATTACHMENT_PORTAL_FILTERS: list[tuple[str, list[tuple[int, str]]]] = [
    ("All files", [(0, "*")]),
    (
        "Images & Videos",
        [
            (0, "*.png"), (0, "*.jpg"), (0, "*.jpeg"), (0, "*.webp"),
            (0, "*.gif"), (0, "*.heic"), (0, "*.heif"), (0, "*.bmp"),
            (0, "*.mp4"), (0, "*.mov"), (0, "*.m4v"), (0, "*.webm"),
            (0, "*.mkv"), (0, "*.avi"),
            (0, "*.PNG"), (0, "*.JPG"), (0, "*.JPEG"), (0, "*.HEIC"),
            (0, "*.MP4"), (0, "*.MOV"),
        ],
    ),
    (
        "Videos",
        [
            (0, "*.mp4"), (0, "*.mov"), (0, "*.m4v"), (0, "*.webm"),
            (0, "*.mkv"), (0, "*.avi"), (0, "*.MP4"), (0, "*.MOV"),
        ],
    ),
    (
        "Images",
        [
            (0, "*.png"), (0, "*.jpg"), (0, "*.jpeg"), (0, "*.webp"),
            (0, "*.gif"), (0, "*.heic"), (0, "*.heif"), (0, "*.bmp"),
            (0, "*.PNG"), (0, "*.JPG"), (0, "*.JPEG"), (0, "*.HEIC"),
        ],
    ),
    (
        "Documents & Text",
        [
            (0, "*.md"), (0, "*.markdown"), (0, "*.txt"), (0, "*.pdf"),
            (0, "*.doc"), (0, "*.docx"), (0, "*.csv"), (0, "*.json"),
            (0, "*.yaml"), (0, "*.yml"), (0, "*.rtf"), (0, "*.log"),
            (0, "*.html"), (0, "*.zip"), (0, "*.MD"), (0, "*.PDF"),
        ],
    ),
]

ATTACHMENT_ZENITY_FILTERS: list[str] = [
    "--file-filter=All files | *",
    "--file-filter=Images & Videos | *.png *.jpg *.jpeg *.webp *.gif *.heic *.mp4 *.mov *.m4v *.webm *.mkv *.avi",
    "--file-filter=Videos | *.mp4 *.mov *.m4v *.webm *.mkv *.avi",
    "--file-filter=Images | *.png *.jpg *.jpeg *.webp *.gif *.heic *.bmp",
    "--file-filter=Documents & Text | *.md *.markdown *.txt *.pdf *.doc *.docx *.csv *.json *.yaml *.yml *.rtf *.log *.zip",
]

TAPBACK_ORDER = ("love", "like", "dislike", "laugh", "emphasize", "question")

TAPBACK_LABELS = {
    "love": "Loved",
    "like": "Liked",
    "dislike": "Disliked",
    "laugh": "Laughed",
    "emphasize": "Emphasized",
    "question": "Questioned",
}

TAPBACK_INT_MAP = {
    2000: ("love", False),
    2001: ("like", False),
    2002: ("dislike", False),
    2003: ("laugh", False),
    2004: ("emphasize", False),
    2005: ("question", False),
    2006: ("emoji", False),
    3000: ("love", True),
    3001: ("like", True),
    3002: ("dislike", True),
    3003: ("laugh", True),
    3004: ("emphasize", True),
    3005: ("question", True),
    3006: ("emoji", True),
}


def parse_tapback_type(raw_type: Any, raw_emoji: Any = None) -> tuple[str, bool, str] | None:
    """Return (type, is_remove, emoji) for a BlueBubbles associatedMessageType."""
    if raw_type is None or raw_type == "":
        return None
    emoji = clean_text(raw_emoji)[:16] if raw_emoji else ""
    if isinstance(raw_type, int):
        mapped = TAPBACK_INT_MAP.get(raw_type)
        if not mapped:
            return None
        base, is_remove = mapped
        if base == "emoji" and not emoji and not is_remove:
            return None
        return base, is_remove, emoji

    s = str(raw_type).strip().lower()
    if not s:
        return None
    if s.lstrip("-").isdigit():
        try:
            mapped = TAPBACK_INT_MAP.get(int(s))
        except ValueError:
            mapped = None
        if mapped:
            base, is_remove = mapped
            if base == "emoji" and not emoji and not is_remove:
                return None
            return base, is_remove, emoji
        return None

    is_remove = s.startswith("-")
    base = s[1:] if is_remove else s
    if base in TAPBACK_LABELS:
        return base, is_remove, ""
    if base == "emoji":
        if not emoji and not is_remove:
            return None
        return "emoji", is_remove, emoji
    return None


class BridgeError(Exception):
    """Structured error raised inside bridge helpers and emitted once by main()."""

    def __init__(self, code_key: str, detail: str = "", exit_code: int = 1) -> None:
        super().__init__(detail or code_key)
        self.code_key = code_key
        self.detail = detail
        self.exit_code = exit_code


def emit(payload: dict[str, Any], code: int = 0) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.write("\n")
    sys.exit(code)


def fail(code_key: str, detail: str = "", exit_code: int = 1) -> None:
    raise BridgeError(code_key, detail, exit_code)


def load_config() -> tuple[str, str]:
    url = os.environ.get("OMARCHY_IMESSAGE_URL", "").strip()
    pw = os.environ.get("OMARCHY_IMESSAGE_PASSWORD", "").strip()
    pw_file = os.environ.get("OMARCHY_IMESSAGE_PASSWORD_FILE", "").strip()

    if CONFIG_FILE.is_file():
        try:
            cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                url = url or str(cfg.get("url") or "").strip()
                pw = pw or str(cfg.get("password") or "").strip()
                pw_file = pw_file or str(cfg.get("passwordFile") or "").strip()
        except Exception as exc:
            fail("config", f"Failed to parse {CONFIG_FILE}: {exc}")

    url = (url or DEFAULT_BB_URL).rstrip("/")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        fail("config", "Invalid BlueBubbles URL")

    if not pw and pw_file:
        candidate = Path(pw_file).expanduser()
        if candidate.is_file():
            try:
                pw = candidate.read_text(encoding="utf-8").strip()
            except Exception as exc:
                fail("config", f"Failed to read password file: {exc}")

    if not pw:
        fail("config", f"Missing BlueBubbles password in {CONFIG_FILE}")

    return url, pw


_SSL_CONTEXT: Any = None
_SSL_LOCK = threading.Lock()


def _get_ssl_context() -> Any:
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        with _SSL_LOCK:
            if _SSL_CONTEXT is None:
                import ssl
                _SSL_CONTEXT = ssl.create_default_context()
    return _SSL_CONTEXT


def _enable_nodelay(sock: socket.socket | None) -> None:
    if sock is None:
        return
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass


class _NoDelayHTTPConnection(http.client.HTTPConnection):
    def connect(self) -> None:
        super().connect()
        _enable_nodelay(self.sock)


class _NoDelayHTTPSConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        _enable_nodelay(self.sock)


class _HTTPPool:
    """Thread-safe HTTP/1.1 keep-alive connection pool keyed by (scheme, host, port)."""

    def __init__(self, max_per_host: int = 8) -> None:
        self._max_per_host = max_per_host
        self._lock = threading.Lock()
        self._idle: dict[tuple[str, str, int], list[http.client.HTTPConnection]] = {}

    @staticmethod
    def _is_stale(conn: http.client.HTTPConnection) -> bool:
        sock = conn.sock
        if sock is None:
            return True
        try:
            readable, _, _ = select.select([sock], [], [], 0.0)
            return bool(readable)
        except Exception:
            return True

    def acquire(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout: float,
    ) -> tuple[http.client.HTTPConnection, bool]:
        key = (scheme, host, port)
        while True:
            conn: http.client.HTTPConnection | None = None
            with self._lock:
                bucket = self._idle.get(key)
                if bucket:
                    conn = bucket.pop()
            if conn is None:
                break
            if self._is_stale(conn):
                try:
                    conn.close()
                except Exception:
                    pass
                continue
            try:
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
                return conn, True
            except Exception:
                try:
                    conn.close()
                except Exception:
                    pass

        if scheme == "https":
            conn = _NoDelayHTTPSConnection(host, port, timeout=timeout, context=_get_ssl_context())
        else:
            conn = _NoDelayHTTPConnection(host, port, timeout=timeout)
        return conn, False

    def release(self, key: tuple[str, str, int], conn: http.client.HTTPConnection) -> None:
        with self._lock:
            bucket = self._idle.setdefault(key, [])
            if len(bucket) < self._max_per_host:
                bucket.append(conn)
                return
        try:
            conn.close()
        except Exception:
            pass

    def close_all(self) -> None:
        with self._lock:
            buckets = list(self._idle.values())
            self._idle.clear()
        for bucket in buckets:
            for conn in bucket:
                try:
                    conn.close()
                except Exception:
                    pass


_HTTP_POOL = _HTTPPool()
atexit.register(_HTTP_POOL.close_all)
_PARSED_URL_CACHE: dict[str, tuple[str, str, int, str]] = {}


def _parse_base_url(base_url: str) -> tuple[str, str, int, str]:
    cached = _PARSED_URL_CACHE.get(base_url)
    if cached is not None:
        return cached
    parsed = urllib.parse.urlparse(base_url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    if scheme not in ("http", "https") or not host:
        fail("config", "Invalid BlueBubbles URL")
    port = parsed.port or (443 if scheme == "https" else 80)
    base_path = parsed.path.rstrip("/")
    res = (scheme, host, port, base_path)
    _PARSED_URL_CACHE[base_url] = res
    return res


def _read_bounded(resp: Any, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ValueError(f"Response exceeded {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def _bb_request_raw(
    base_url: str,
    password: str,
    method: str,
    path: str,
    *,
    query: dict[str, Any] | None = None,
    json_body: Any = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT_SEC,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_not_modified: bool = False,
) -> tuple[int, bytes, dict[str, str]]:
    scheme, host, port, base_path = _parse_base_url(base_url)
    params: dict[str, Any] = {"password": password}
    if query:
        params.update(query)
    qs = urllib.parse.urlencode(params)
    target = f"{base_path}{path}?{qs}"

    data = raw_body
    headers: dict[str, str] = {"Connection": "keep-alive"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    if extra_headers:
        headers.update(extra_headers)

    pool_key = (scheme, host, port)
    eff_timeout = max(0.2, float(timeout))

    for attempt in range(2):
        conn, reused = _HTTP_POOL.acquire(scheme, host, port, eff_timeout)
        try:
            conn.request(method, target, body=data, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            can_reuse = (
                not resp.will_close
                and resp.version == 11
                and resp_headers.get("connection", "").lower() != "close"
            )

            if status == 304 and allow_not_modified:
                resp.read()
                if can_reuse:
                    _HTTP_POOL.release(pool_key, conn)
                else:
                    conn.close()
                return status, b"", resp_headers

            if status >= 400:
                body_snippet = ""
                try:
                    body_snippet = resp.read(512).decode("utf-8", "replace")
                except Exception:
                    pass
                conn.close()
                if status in (401, 403):
                    fail("auth", f"HTTP {status}: {body_snippet}")
                fail("http", f"HTTP {status}: {body_snippet}")

            raw = _read_bounded(resp, max_bytes)
            if can_reuse:
                _HTTP_POOL.release(pool_key, conn)
            else:
                conn.close()
            return status, raw, resp_headers
        except BridgeError:
            raise
        except (
            http.client.RemoteDisconnected,
            http.client.BadStatusLine,
            BrokenPipeError,
            ConnectionResetError,
        ) as exc:
            try:
                conn.close()
            except Exception:
                pass
            if reused and attempt == 0:
                continue
            fail("network", str(exc))
        except (socket.timeout, TimeoutError) as exc:
            try:
                conn.close()
            except Exception:
                pass
            fail("timeout", str(exc))
        except ValueError as exc:
            try:
                conn.close()
            except Exception:
                pass
            fail("oversized", str(exc))
        except (OSError, http.client.HTTPException) as exc:
            try:
                conn.close()
            except Exception:
                pass
            msg = str(exc)
            if "timed out" in msg.lower():
                fail("timeout", msg)
            fail("network", msg)
    raise AssertionError("unreachable")


def bb_request(
    base_url: str,
    password: str,
    method: str,
    path: str,
    *,
    query: dict[str, Any] | None = None,
    json_body: Any = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = HTTP_TIMEOUT_SEC,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> tuple[bytes, str]:
    _, raw, resp_headers = _bb_request_raw(
        base_url,
        password,
        method,
        path,
        query=query,
        json_body=json_body,
        raw_body=raw_body,
        content_type=content_type,
        timeout=timeout,
        max_bytes=max_bytes,
    )
    return raw, resp_headers.get("content-type", "")


def bb_json(
    base_url: str,
    password: str,
    method: str,
    path: str,
    **kwargs: Any,
) -> dict[str, Any]:
    raw, _ = bb_request(base_url, password, method, path, **kwargs)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        fail("unreadable", f"Invalid JSON from BlueBubbles: {exc}")
    if not isinstance(parsed, dict):
        fail("unreadable", "Expected JSON object from BlueBubbles")
    return parsed


def normalize_handle(addr: str) -> str:
    s = (addr or "").strip()
    if not s:
        return ""
    if "@" in s:
        return s.lower()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if digits:
        return "+" + digits if s.startswith("+") else digits
    return s.lower()


def format_handle(addr: str) -> str:
    s = (addr or "").strip()
    if not s:
        return "Unknown"
    if "@" in s:
        return s
    digits = re.sub(r"\D", "", s)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return s


# Per-process parsed-JSON cache keyed by path -> ((mtime_ns, size, ino), data).
# bridge.py is a short-lived CLI; a command like `chats` reads seen/notified/prefs
# and the contact caches, then update_json_locked re-reads the same files.
_JSON_CACHE: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}


def load_json_file(path: Path) -> dict[str, Any]:
    key = str(path)
    try:
        st = os.stat(key)
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _JSON_CACHE.get(key)
    if hit is not None and hit[0] == sig:
        return dict(hit[1])
    try:
        with open(key, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    _JSON_CACHE[key] = (sig, data)
    return dict(data)


def save_json_atomic(path: Path, data: dict[str, Any], mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{os.urandom(3).hex()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, mode)
    tmp.replace(path)
    _JSON_CACHE.pop(str(path), None)


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def update_json_locked(
    path: Path,
    mutator: Callable[[dict[str, Any]], bool],
    mode: int = 0o600,
) -> dict[str, Any]:
    with file_lock(path):
        data = load_json_file(path)
        if mutator(data):
            save_json_atomic(path, data, mode=mode)
        return data


def load_contacts_map(base_url: str, password: str, allow_network: bool = True) -> dict[str, str]:
    contacts: dict[str, str] = {}

    # 1. BlueBubbles /api/v1/contact (cached on disk with TTL, ETag, and failure backoff)
    cached = load_json_file(CONTACTS_CACHE_FILE)
    now = time.time()
    fetched_at = float(cached.get("fetchedAt") or 0)
    retry_after = float(cached.get("retryAfter") or 0)
    cached_etag = str(cached.get("etag") or "").strip()
    bb_map = cached.get("map") if isinstance(cached.get("map"), dict) else None
    is_normalized = cached.get("normalized") is True
    in_backoff = retry_after > now
    need_fetch = allow_network and (not in_backoff) and (
        bb_map is None or (now - fetched_at) > CONTACTS_TTL_SEC
    )
    if need_fetch:
        extra_headers = {"If-None-Match": cached_etag} if (cached_etag and bb_map is not None) else None
        try:
            status, raw, resp_headers = _bb_request_raw(
                base_url,
                password,
                "GET",
                "/api/v1/contact",
                extra_headers=extra_headers,
                timeout=CONTACTS_TIMEOUT_SEC,
                allow_not_modified=True,
            )
            new_etag = resp_headers.get("etag", cached_etag).strip()
            if status == 304 and bb_map is not None:
                save_json_atomic(
                    CONTACTS_CACHE_FILE,
                    {
                        "fetchedAt": now,
                        "etag": new_etag,
                        "retryAfter": 0,
                        "normalized": is_normalized,
                        "map": bb_map,
                    },
                )
            else:
                res = json.loads(raw.decode("utf-8"))
                fresh_map: dict[str, str] = {}
                for entry in (res.get("data") if isinstance(res, dict) else None) or []:
                    if not isinstance(entry, dict):
                        continue
                    name = (entry.get("displayName") or "").strip()
                    if not name:
                        first = (entry.get("firstName") or "").strip()
                        last = (entry.get("lastName") or "").strip()
                        name = f"{first} {last}".strip()
                    if not name:
                        continue
                    for ph in entry.get("phoneNumbers") or []:
                        addr = ph.get("address") if isinstance(ph, dict) else str(ph)
                        key = normalize_handle(addr or "")
                        if key:
                            fresh_map[key] = name
                    for em in entry.get("emails") or []:
                        addr = em.get("address") if isinstance(em, dict) else str(em)
                        key = normalize_handle(addr or "")
                        if key:
                            fresh_map[key] = name
                bb_map = fresh_map
                is_normalized = True
                save_json_atomic(
                    CONTACTS_CACHE_FILE,
                    {
                        "fetchedAt": now,
                        "etag": new_etag,
                        "retryAfter": 0,
                        "normalized": True,
                        "map": bb_map,
                    },
                )
        except (BridgeError, Exception):
            # Never fail a chat fetch just because contacts lookup failed; back off
            # retries so a broken /api/v1/contact does not stall every 15s poll.
            bb_map = cached.get("map") if isinstance(cached.get("map"), dict) else {}
            try:
                save_json_atomic(
                    CONTACTS_CACHE_FILE,
                    {
                        "fetchedAt": fetched_at,
                        "etag": cached_etag,
                        "retryAfter": now + CONTACTS_FAIL_BACKOFF_SEC,
                        "normalized": is_normalized,
                        "map": bb_map,
                    },
                )
            except Exception:
                pass

    if is_normalized and isinstance(bb_map, dict):
        for k, v in bb_map.items():
            if isinstance(k, str) and isinstance(v, str) and v:
                contacts[k] = v
    else:
        for k, v in (bb_map or {}).items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                contacts[normalize_handle(k)] = v.strip()

    # 2. Local vCard import (~/.config/omarchy-imessage/imported-contacts.json)
    imported = load_json_file(IMPORTED_CONTACTS_FILE)
    for k, v in imported.items():
        if isinstance(k, str) and isinstance(v, str) and v.strip():
            contacts[normalize_handle(k)] = v.strip()

    # 3. Local aliases (~/.config/omarchy-imessage/aliases.json) win over everything
    aliases = load_json_file(ALIASES_FILE)
    for k, v in aliases.items():
        if isinstance(k, str) and isinstance(v, str) and v.strip():
            contacts[normalize_handle(k)] = v.strip()

    return contacts


def resolve_name(addr: str, contacts: dict[str, str]) -> str:
    norm = normalize_handle(addr)
    if norm and norm in contacts:
        return contacts[norm]
    return format_handle(addr)


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    # Strip iMessage's U+FFFC attachment placeholder and control chars except newlines
    s = raw.replace("\ufffc", "")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return s.strip()


def sanitize_filename(name: str, fallback: str = "attachment") -> str:
    base = os.path.basename((name or "").strip())
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    if not base:
        return fallback
    return base[:120]


def guess_mime_type(name: str) -> str:
    ext = Path(name or "").suffix.lower()
    if ext in EXTRA_MIMES:
        return EXTRA_MIMES[ext]
    import mimetypes
    mime_type, _ = mimetypes.guess_type(name)
    return mime_type or "application/octet-stream"


def classify_attachment(name: str, mime_type: str = "") -> str:
    mime = (mime_type or "").split(";", 1)[0].strip().lower()
    tname = (name or "").strip().lower()
    if mime.startswith("image/") or any(tname.endswith(ext) for ext in IMAGE_EXTS):
        return "image"
    if mime.startswith("video/") or any(tname.endswith(ext) for ext in VIDEO_EXTS):
        return "video"
    if mime.startswith("audio/") or any(tname.endswith(ext) for ext in AUDIO_EXTS):
        return "audio"
    if (
        mime.startswith("text/")
        or mime in ("application/pdf", "application/json", "application/xml", "application/rtf")
        or any(tname.endswith(ext) for ext in DOC_EXTS)
    ):
        return "document"
    return "file"


def is_plugin_payload(att: dict[str, Any]) -> bool:
    tname = (att.get("transferName") or "").lower()
    mime = (att.get("mimeType") or "").lower()
    return tname.endswith(".pluginpayloadattachment") or (not mime and ".pluginpayload" in tname)


def is_group_photo_action(row: dict[str, Any]) -> bool:
    try:
        return int(row.get("itemType") or 0) == 3 and int(row.get("groupActionType") or 0) == 1
    except (TypeError, ValueError):
        return False


def is_visible_attachment(att: dict[str, Any], row: dict[str, Any]) -> bool:
    if is_plugin_payload(att):
        return False
    if is_group_photo_action(row):
        name = str(att.get("transferName") or "").strip()
        mime = str(att.get("mimeType") or "").strip()
        uti = str(att.get("uti") or "").strip()
        if name == "GroupPhotoImage" and not mime and not uti:
            return False
    return True


def visible_attachments(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        a for a in (row.get("attachments") or [])
        if isinstance(a, dict) and is_visible_attachment(a, row)
    ]


def is_hidden_group_photo_action(row: dict[str, Any]) -> bool:
    if not is_group_photo_action(row):
        return False
    atts = [a for a in (row.get("attachments") or []) if isinstance(a, dict)]
    return bool(atts) and not visible_attachments(row)


def is_image_attachment(att: dict[str, Any]) -> bool:
    if is_plugin_payload(att):
        return False
    return classify_attachment(
        str(att.get("transferName") or ""),
        str(att.get("mimeType") or ""),
    ) == "image"


def is_video_attachment(att: dict[str, Any]) -> bool:
    if is_plugin_payload(att):
        return False
    return classify_attachment(
        str(att.get("transferName") or ""),
        str(att.get("mimeType") or ""),
    ) == "video"


def format_attachment_summary(atts: list[dict[str, Any]]) -> str:
    if not atts:
        return ""
    if any(is_image_attachment(a) for a in atts):
        return "[Image]" if len(atts) == 1 else f"[{len(atts)} images]"
    if any(is_video_attachment(a) for a in atts):
        return "[Video]" if len(atts) == 1 else f"[{len(atts)} videos]"
    return f"[{sanitize_filename(atts[0].get('transferName') or 'Attachment')}]"


def safe_guid_hash(guid: str) -> str:
    import hashlib
    return hashlib.sha256(guid.encode("utf-8")).hexdigest()[:24]


_THUMB_EXTS = (".png", ".jpg", ".webp", ".gif", ".heic", ".heif", ".bmp", ".img")
_THUMB_INDEX: dict[str, str] | None = None
_THUMB_LOCK = threading.Lock()


def _thumb_index() -> dict[str, str]:
    """Map `thumb_<hash>` stems to the best cached file, scanning the dir once."""
    global _THUMB_INDEX
    idx = _THUMB_INDEX
    if idx is not None:
        return idx
    with _THUMB_LOCK:
        if _THUMB_INDEX is not None:
            return _THUMB_INDEX
        idx = {}
        best_rank: dict[str, int] = {}
        if ATTACHMENTS_DIR.is_dir():
            try:
                with os.scandir(ATTACHMENTS_DIR) as it:
                    for de in it:
                        name = de.name
                        if not name.startswith("thumb_"):
                            continue
                        stem, dot, ext = name.rpartition(".")
                        ext_dot = "." + ext
                        if not dot or ext_dot not in _THUMB_EXTS:
                            continue
                        try:
                            if not de.is_file() or de.stat().st_size <= 0:
                                continue
                        except OSError:
                            continue
                        rank = _THUMB_EXTS.index(ext_dot)
                        prev = best_rank.get(stem)
                        if prev is None or rank < prev:
                            best_rank[stem] = rank
                            idx[stem] = de.path
            except OSError:
                pass
        _THUMB_INDEX = idx
        return idx


def _remember_thumb(path_str: str) -> None:
    global _THUMB_INDEX
    idx = _THUMB_INDEX
    if idx is None:
        return
    name = os.path.basename(path_str)
    stem, dot, _ext = name.rpartition(".")
    if dot:
        idx[stem] = path_str


def find_cached_thumb(guid: str) -> str:
    if not guid:
        return ""
    return _thumb_index().get(f"thumb_{safe_guid_hash(guid)}", "")


def ensure_thumb(
    base_url: str,
    password: str,
    guid: str,
    mime_hint: str = "",
    *,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> str:
    guid = str(guid or "").strip()
    if not guid:
        return ""
    existing = find_cached_thumb(guid)
    if existing:
        return existing
    ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    ext = IMAGE_MIMES.get(mime_hint.lower(), ".jpg")
    dest = ATTACHMENTS_DIR / f"thumb_{safe_guid_hash(guid)}{ext}"
    try:
        enc_guid = urllib.parse.quote(guid, safe="")
        raw, ctype = bb_request(
            base_url,
            password,
            "GET",
            f"/api/v1/attachment/{enc_guid}/download",
            query={"height": 320, "quality": "good"},
            timeout=timeout,
            max_bytes=MAX_THUMB_BYTES,
        )
        if not raw:
            return ""
        # Match actual returned content-type if BlueBubbles transcoded HEIC -> PNG/JPEG
        actual_mime = ctype.split(";", 1)[0].strip().lower()
        if actual_mime in IMAGE_MIMES:
            dest = ATTACHMENTS_DIR / f"thumb_{safe_guid_hash(guid)}{IMAGE_MIMES[actual_mime]}"
        tmp = dest.with_suffix(dest.suffix + f".tmp.{os.getpid()}.{os.urandom(3).hex()}")
        tmp.write_bytes(raw)
        os.chmod(tmp, 0o600)
        tmp.replace(dest)
        _remember_thumb(str(dest))
        return str(dest)
    except (BridgeError, Exception):
        return ""


def prune_old_cache(
    directory: Path,
    max_files: int = 200,
    max_total_bytes: int | None = None,
) -> None:
    if not directory.is_dir():
        return
    try:
        entries: list[tuple[float, int, str]] = []
        with os.scandir(directory) as it:
            for de in it:
                try:
                    if not de.is_file():
                        continue
                    st = de.stat()
                    entries.append((st.st_mtime, st.st_size, de.path))
                except OSError:
                    continue
        if len(entries) <= max_files and max_total_bytes is None:
            return
        entries.sort(key=lambda item: item[0], reverse=True)
        total_bytes = 0
        for idx, (_mtime, size, path_str) in enumerate(entries):
            if idx >= max_files:
                try:
                    os.unlink(path_str)
                except OSError:
                    pass
                continue
            if max_total_bytes is not None and idx > 0 and (total_bytes + size) > max_total_bytes:
                try:
                    os.unlink(path_str)
                except OSError:
                    pass
                continue
            total_bytes += size
    except Exception:
        pass
    if directory == ATTACHMENTS_DIR:
        global _THUMB_INDEX
        _THUMB_INDEX = None


def neutralize_markup(text: str) -> str:
    s = (text or "").replace("\x00", "")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def safe_headline(text: str) -> str:
    s = neutralize_markup(clean_text(text))[:100]
    # Prevent a leading dash from ever being parsed as an option flag
    while s.startswith("-"):
        s = s[1:].lstrip()
    return s or "iMessage"


_WEB_OTP_RE = re.compile(
    r"(?:^|\n)@[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\s+#([0-9]{4,8}|[0-9]{3}[-\s][0-9]{3})(?![0-9])",
    re.IGNORECASE,
)
_GOOGLE_OTP_RE = re.compile(r"(?:^|[^A-Za-z0-9])G-([0-9]{6})(?![0-9])")
_STRIP_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_STRIP_EMAIL_RE = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
_STRIP_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
_STRIP_CURRENCY_RE = re.compile(r"[$€£¥]\s?\d[\d,]*(?:\.\d+)?")
_STRIP_DATE_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})\b")
_NON_OTP_CODE_PREFIX_RE = re.compile(
    r"\b(?:promo|coupon|discount|referral|zip|postal|area|country|dress|source|error|status|gift|voucher)\s+code\b",
    re.IGNORECASE,
)
_OTP_KEYWORD_RE = re.compile(
    r"\b(?:verification|verify|verifying|one[- ]time|otp|2fa|mfa|passcode|pass\s*code|"
    r"security\s+code|login\s+code|sign[- ]?in\s+code|auth(?:entication|orization)?\s+code|"
    r"confirmation\s+code|access\s+code|validation\s+code|reset\s+code|recovery\s+code|"
    r"account\s+code|pin|code)\b",
    re.IGNORECASE,
)
_OTP_AFTER_KW_RE = re.compile(
    r"\b(?:verification|verify|verifying|one[- ]time|otp|2fa|mfa|passcode|pass\s*code|"
    r"security\s+code|login\s+code|sign[- ]?in\s+code|auth(?:entication|orization)?\s+code|"
    r"confirmation\s+code|access\s+code|validation\s+code|reset\s+code|recovery\s+code|"
    r"account\s+code|pin|code)\b[^.!?\n]{0,40}?(?:^|[^\d])(\d{4,8}|\d{3}[-\s]\d{3}|\d{4}[-\s]\d{4})(?!\d)",
    re.IGNORECASE,
)
_OTP_BEFORE_KW_RE = re.compile(
    r"(?:^|[^\d])(\d{4,8}|\d{3}[-\s]\d{3})(?!\d)[^.!?\n]{0,36}?\b"
    r"(?:is\s+(?:your|the)\b[^.!?\n]{0,28}?\b(?:code|otp|passcode|pin|verification|2fa|one[- ]time)|"
    r"to\s+(?:verify|confirm|sign\s*in|log\s*in|authenticate))\b",
    re.IGNORECASE,
)
_OTP_ALNUM_RE = re.compile(
    r"\b(?:verification|security|login|sign[- ]?in|confirmation|one[- ]time|2fa|auth(?:entication)?)"
    r"\s+(?:code|otp|passcode)\s*(?:is\b|:)\s*([A-Z0-9]{6,8})\b|"
    r"\b(?:otp|passcode|2fa\s+code)\s*(?:is\b|:)\s*([A-Z0-9]{6,8})\b",
    re.IGNORECASE,
)
_OTP_BARE_RE = re.compile(r"^(\d{5,8}|\d{3}-\d{3})\.?$")
_OTP_UNIT_FOLLOW_RE = re.compile(r"^\s*(?:min(?:s|utes?)?|sec(?:s|onds?)?|hr|hrs|hours?|days?|%|am|pm)\b", re.IGNORECASE)
_OTP_TOKEN_SCAN_RE = re.compile(r"(?:^|[^\d])(\d{4,8}|\d{3}-\d{3})(?!\d)")
_VALID_AUTH_CODE_RE = re.compile(r"^[A-Za-z0-9]{4,10}$")


def _normalize_auth_code(raw: str) -> str:
    code = re.sub(r"[-\s]+", "", str(raw or "")).strip()
    if len(code) < 4 or len(code) > 8:
        return ""
    if not code.isalnum() or not any(ch.isdigit() for ch in code):
        return ""
    return code


def extract_auth_code(text: str) -> str:
    """Extract a 2FA / OTP verification code from message text, or empty string."""
    s = str(text or "")
    if len(s) < 4 or len(s) > 2000 or not any(ch.isdigit() for ch in s):
        return ""

    m = _WEB_OTP_RE.search(s)
    if m:
        return _normalize_auth_code(m.group(1))

    m = _GOOGLE_OTP_RE.search(s)
    if m:
        return _normalize_auth_code(m.group(1))

    m = _OTP_BARE_RE.match(s.strip())
    if m:
        return _normalize_auth_code(m.group(1))

    cleaned = _STRIP_URL_RE.sub(" ", s)
    cleaned = _STRIP_EMAIL_RE.sub(" ", cleaned)
    cleaned = _STRIP_PHONE_RE.sub(" ", cleaned)
    cleaned = _STRIP_CURRENCY_RE.sub(" ", cleaned)
    cleaned = _STRIP_DATE_RE.sub(" ", cleaned)
    cleaned = _NON_OTP_CODE_PREFIX_RE.sub(" ", cleaned)

    if not _OTP_KEYWORD_RE.search(cleaned):
        return ""

    m = _OTP_AFTER_KW_RE.search(cleaned)
    if m:
        tail = cleaned[m.end():]
        if not _OTP_UNIT_FOLLOW_RE.match(tail):
            c1 = _normalize_auth_code(m.group(1))
            if c1:
                return c1

    m = _OTP_BEFORE_KW_RE.search(cleaned)
    if m:
        c2 = _normalize_auth_code(m.group(1))
        if c2:
            return c2

    m = _OTP_ALNUM_RE.search(cleaned)
    if m:
        tok = m.group(1) or m.group(2) or ""
        if any(c.isdigit() for c in tok) and any("A" <= c <= "Z" for c in tok) and tok == tok.upper():
            return _normalize_auth_code(tok)

    if len(cleaned) <= 280:
        candidates: list[str] = []
        for match in _OTP_TOKEN_SCAN_RE.finditer(cleaned):
            if len(candidates) >= 6:
                break
            if _OTP_UNIT_FOLLOW_RE.match(cleaned[match.end():]):
                continue
            cand = _normalize_auth_code(match.group(1))
            if not cand:
                continue
            if len(cand) == 4 and cand.isdigit() and 1900 <= int(cand) <= 2099:
                continue
            candidates.append(cand)
        for cand in candidates:
            if len(cand) == 6:
                return cand
        if candidates:
            return candidates[0]

    return ""


def copy_to_clipboard(text: str) -> None:
    """Write text to the Wayland clipboard via wl-copy without blocking on its daemon."""
    import subprocess
    wl_copy = os.environ.get("OMARCHY_IMESSAGE_WL_COPY_BIN", "wl-copy")
    try:
        proc = subprocess.run(
            [wl_copy],
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
    except FileNotFoundError:
        fail("clipboard", "wl-copy not installed")
    except subprocess.TimeoutExpired:
        fail("clipboard", "Clipboard timed out")
    if proc.returncode != 0:
        fail("clipboard", f"wl-copy exited with status {proc.returncode}")


def send_transient_notice(headline: str, body: str) -> bool:
    import subprocess
    notif_bin = os.environ.get("OMARCHY_IMESSAGE_NOTIFY_BIN", "omarchy-notification-send")
    safe_head = safe_headline(headline)
    safe_body = neutralize_markup(clean_text(body))[:240]
    cmd = [
        notif_bin,
        "--app-name", "iMessage",
        "-g", "󰆏",
        "-u", "low",
        "--transient",
        "-t", "2500",
        "--body-text", safe_body,
        safe_head,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
        return proc.returncode == 0
    except Exception:
        return False


def send_desktop_notification(
    chat_guid: str,
    headline: str,
    body: str,
    image_path: str = "",
    auth_code: str = "",
) -> bool:
    import subprocess
    notif_bin = os.environ.get("OMARCHY_IMESSAGE_NOTIFY_BIN", "omarchy-notification-send")
    safe_head = safe_headline(headline)
    safe_body = neutralize_markup(clean_text(body))[:240] or "New message"
    cmd = [
        notif_bin,
        "--app-name", "iMessage",
        "-g", "󰌋" if auth_code else "󰍩",
        "-u", "normal",
        "--body-text", safe_body,
    ]
    if image_path and Path(image_path).is_file():
        cmd.extend(["--image", image_path])
    cmd.append(safe_head)
    clean_code = str(auth_code or "").strip()
    if clean_code and _VALID_AUTH_CODE_RE.match(clean_code) and not chat_guid.startswith("-"):
        bridge_script = str(Path(__file__).resolve())
        cmd.extend([
            "--action", f"Copy {clean_code}",
            sys.executable, bridge_script, "copy-code", "--code", clean_code, "--notify",
            "--action", "Open",
            "omarchy-shell", PLUGIN_ID, "openChat", chat_guid,
        ])
    else:
        cmd.extend(["--exec", "omarchy-shell", PLUGIN_ID, "openChat", chat_guid])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
        return proc.returncode == 0
    except Exception:
        return False


def fetch_latest_incoming_detail(
    base_url: str,
    password: str,
    chat_guid: str,
    contacts: dict[str, str],
    since_ms: int = 0,
    *,
    detail_timeout: float = NOTIFY_DETAIL_TIMEOUT_SEC,
    thumb_deadline: float | None = None,
) -> dict[str, Any] | None:
    """Fetch recent messages to find the newest real incoming message (skipping tapbacks)."""
    try:
        res = bb_json(
            base_url,
            password,
            "POST",
            "/api/v1/message/query",
            json_body={
                "chatGuid": chat_guid,
                "limit": 5,
                "offset": 0,
                "sort": "DESC",
                "with": ["attachment", "handle"],
            },
            timeout=detail_timeout,
        )
        rows = [r for r in (res.get("data") or []) if isinstance(r, dict)]
        row: dict[str, Any] | None = None
        for candidate in rows:
            if candidate.get("isSystemMessage") or candidate.get("associatedMessageType"):
                continue
            cand_date = int(candidate.get("dateCreated") or 0)
            if since_ms > 0 and cand_date <= since_ms:
                break
            if candidate.get("isFromMe"):
                return None
            row = candidate
            break
        if row is None:
            return None
        handle_obj = row.get("handle") if isinstance(row.get("handle"), dict) else {}
        sender_addr = str(handle_obj.get("address") or "").strip()
        sender_name = resolve_name(sender_addr, contacts) if sender_addr else ""
        text = clean_text(row.get("text"))
        raw_atts = visible_attachments(row)
        if is_hidden_group_photo_action(row) and not text:
            return None
        thumb_path = ""
        for att in raw_atts:
            if is_image_attachment(att):
                att_guid = str(att.get("guid") or "").strip()
                thumb_path = find_cached_thumb(att_guid)
                if not thumb_path and att_guid:
                    thumb_timeout = NOTIFY_THUMB_TIMEOUT_SEC
                    if thumb_deadline is not None:
                        rem = thumb_deadline - time.monotonic()
                        if rem < 0.35:
                            break
                        thumb_timeout = min(NOTIFY_THUMB_TIMEOUT_SEC, rem)
                    thumb_path = ensure_thumb(
                        base_url,
                        password,
                        att_guid,
                        str(att.get("mimeType") or ""),
                        timeout=thumb_timeout,
                    )
                if thumb_path:
                    break
        if not text and raw_atts:
            text = format_attachment_summary(raw_atts)
        return {
            "senderName": sender_name,
            "text": text,
            "thumbPath": thumb_path,
        }
    except (BridgeError, Exception):
        return {"_error": True}


def cmd_chats(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    limit = max(1, min(int(args.limit), 25))
    contacts = load_contacts_map(base_url, password)
    seen = load_json_file(SEEN_FILE)
    notified = load_json_file(NOTIFIED_FILE)
    prefs = load_json_file(PREFS_FILE)
    muted = bool(prefs.get("muted", False))
    active_chat = (args.active_chat or "").strip()
    allow_notify = bool(args.notify) and (not muted)
    auto_copy_2fa = bool(getattr(args, "auto_copy_2fa", False))

    res = bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/chat/query",
        json_body={
            "limit": min(limit + 15, 40),
            "offset": 0,
            "with": ["lastMessage", "participants"],
            "sort": "lastmessage",
        },
        timeout=CHAT_QUERY_TIMEOUT_SEC,
    )

    chats_out: list[dict[str, Any]] = []
    unread_chats = 0
    notify_candidates: list[dict[str, Any]] = []
    notified_updates: dict[str, int] = {}
    notified_chat_ts = [
        int(v)
        for k, v in notified.items()
        if not k.startswith("_") and isinstance(v, (int, float)) and int(v) > 0
    ]
    is_first_notify_run = not notified_chat_ts and not int(notified.get("_baselineMs") or 0)
    notify_baseline_ms = int(notified.get("_baselineMs") or 0)
    if not is_first_notify_run and notify_baseline_ms <= 0 and notified_chat_ts:
        notify_baseline_ms = max(notified_chat_ts)

    seen_chat_ts = [
        int(v)
        for k, v in seen.items()
        if not k.startswith("_") and isinstance(v, (int, float)) and int(v) > 0
    ]
    is_first_seen_run = not seen_chat_ts and not int(seen.get("_baselineMs") or 0)
    baseline_ms = int(seen.get("_baselineMs") or 0)
    seen_dirty = False
    if not is_first_seen_run and baseline_ms <= 0 and seen_chat_ts:
        baseline_ms = max(seen_chat_ts)
        seen_dirty = True

    for row in res.get("data") or []:
        if not isinstance(row, dict):
            continue
        if row.get("isArchived"):
            continue
        guid = str(row.get("guid") or "").strip()
        if not guid:
            continue

        participants_raw = row.get("participants") or []
        addresses = [
            str(p.get("address") or "").strip()
            for p in participants_raw
            if isinstance(p, dict) and str(p.get("address") or "").strip()
        ]
        is_group = (";+;" in guid) or (row.get("style") == 43) or (len(addresses) > 1)
        display_name = clean_text(row.get("displayName"))
        chat_id = str(row.get("chatIdentifier") or "").strip()
        primary_handle = addresses[0] if addresses else chat_id

        if display_name:
            title = display_name
        elif is_group and addresses:
            names = [resolve_name(a, contacts) for a in addresses[:3]]
            title = ", ".join(names)
            if len(addresses) > 3:
                title += f" +{len(addresses) - 3}"
        else:
            title = resolve_name(primary_handle, contacts)

        subtitle = ""
        if is_group:
            n = len(addresses)
            subtitle = f"{n} people" if n > 0 else "Group"
        else:
            formatted = format_handle(primary_handle)
            if title != formatted:
                subtitle = formatted

        last = row.get("lastMessage") if isinstance(row.get("lastMessage"), dict) else {}
        last_date = int(last.get("dateCreated") or 0)
        last_from_me = bool(last.get("isFromMe"))
        last_assoc = last.get("associatedMessageType")
        parsed_last_assoc = parse_tapback_type(last_assoc) if last_assoc else None
        is_removed_tapback = bool(parsed_last_assoc and parsed_last_assoc[1])
        last_text = clean_text(last.get("text"))
        last_atts = visible_attachments(last)
        if not last_text and last_atts:
            last_text = format_attachment_summary(last_atts)

        seen_ts = int(seen.get(guid) or 0)
        effective_seen = seen_ts if seen_ts > 0 else baseline_ms
        # First run initializes baseline so old history doesn't light up as unread;
        # afterwards, brand-new chats arriving after baseline_ms still mark unread.
        unread = (
            (not is_first_seen_run)
            and (not last_from_me)
            and (not is_removed_tapback)
            and last_date > 0
            and effective_seen > 0
            and last_date > effective_seen
        )
        if unread:
            unread_chats += 1

        # Track desktop notification watermarks per chat. Chats that will not
        # notify (own messages, muted, active chat, tapbacks, first-run baseline)
        # advance immediately; alert candidates only advance after a notification
        # is actually delivered (or the thread has nothing notifiable), so capped
        # or failed alerts are retried on the next poll instead of being dropped.
        prev_notified = int(notified.get(guid) or 0)
        effective_notified = prev_notified if prev_notified > 0 else notify_baseline_ms
        if last_date > prev_notified:
            if (
                not is_first_notify_run
                and allow_notify
                and (not last_from_me)
                and (not is_removed_tapback)
                and last_date > effective_notified
                and guid != active_chat
            ):
                notify_candidates.append({
                    "guid": guid,
                    "title": title,
                    "isGroup": is_group,
                    "lastText": last_text,
                    "lastDateMs": last_date,
                    "sinceMs": effective_notified,
                    "isTapback": bool(last_assoc),
                })
            else:
                notified_updates[guid] = last_date

        chats_out.append({
            "guid": guid,
            "title": title[:100],
            "subtitle": subtitle[:80],
            "handle": primary_handle if not is_group else "",
            "isGroup": is_group,
            "participantCount": len(addresses),
            "lastText": last_text[:180],
            "lastDateMs": last_date,
            "lastFromMe": last_from_me,
            "unread": unread,
        })
        if len(chats_out) >= limit:
            break

    # Seed seen baseline for unseen chats on very first run so existing history isn't all unread
    if is_first_seen_run and chats_out:
        dates = [c["lastDateMs"] for c in chats_out if c["lastDateMs"] > 0]
        if dates:
            seed_map = {c["guid"]: c["lastDateMs"] for c in chats_out if c["lastDateMs"] > 0}
            seed_baseline = max(dates)
            try:
                def _seed_seen(cur: dict[str, Any]) -> bool:
                    changed = False
                    if not int(cur.get("_baselineMs") or 0):
                        cur["_baselineMs"] = seed_baseline
                        changed = True
                    for k, v in seed_map.items():
                        if v > int(cur.get(k) or 0):
                            cur[k] = v
                            changed = True
                    return changed

                update_json_locked(SEEN_FILE, _seed_seen)
            except Exception:
                pass
    elif seen_dirty and baseline_ms > 0:
        try:
            def _save_baseline(cur: dict[str, Any]) -> bool:
                if not int(cur.get("_baselineMs") or 0):
                    cur["_baselineMs"] = baseline_ms
                    return True
                return False

            update_json_locked(SEEN_FILE, _save_baseline)
        except Exception:
            pass

    # Save updated notification watermarks before firing notifications so a crash never double-notifies
    if notified_updates or (is_first_notify_run and chats_out):
        notify_dates = [c["lastDateMs"] for c in chats_out if c["lastDateMs"] > 0]
        notify_seed_base = max(notify_dates) if notify_dates else notify_baseline_ms
        try:
            def _merge_notified(cur: dict[str, Any]) -> bool:
                changed = False
                if notify_seed_base > 0 and not int(cur.get("_baselineMs") or 0):
                    cur["_baselineMs"] = notify_seed_base
                    changed = True
                for k, v in notified_updates.items():
                    if v > int(cur.get(k) or 0):
                        cur[k] = v
                        changed = True
                return changed

            update_json_locked(NOTIFIED_FILE, _merge_notified)
        except Exception:
            pass

    notified_sent = 0
    confirmed_updates: dict[str, int] = {}
    if notify_candidates:
        # Keep total notification + thumbnail work strictly bounded well under
        # QML's 20s poll timeout; skip slow uncached thumb downloads rather than
        # stalling the chat list refresh.
        notify_deadline = time.monotonic() + NOTIFY_PHASE_BUDGET_SEC
        for cand in notify_candidates[:3]:
            rem = notify_deadline - time.monotonic()
            if rem <= 0.35:
                if cand.get("isTapback"):
                    # Tapbacks are retried next poll rather than silently dropped.
                    continue
                detail: dict[str, Any] | None = {
                    "senderName": "",
                    "text": cand["lastText"],
                    "thumbPath": "",
                }
            else:
                detail = fetch_latest_incoming_detail(
                    base_url,
                    password,
                    cand["guid"],
                    contacts,
                    since_ms=int(cand.get("sinceMs") or 0),
                    detail_timeout=min(NOTIFY_DETAIL_TIMEOUT_SEC, rem),
                    thumb_deadline=notify_deadline,
                )
                if detail is None:
                    # Tapback on an older message, system message, or own message:
                    # nothing to alert on, so advance the watermark now.
                    confirmed_updates[cand["guid"]] = int(cand["lastDateMs"])
                    continue
                if detail.get("_error"):
                    # Transient fetch failure: leave the watermark untouched to retry.
                    continue
            headline = cand["title"]
            if cand["isGroup"] and detail.get("senderName"):
                headline = f"{cand['title']}: {detail['senderName']}"
            body = detail.get("text") or cand["lastText"] or "New message"
            auth_code = extract_auth_code(body)
            if auth_code and auto_copy_2fa:
                try:
                    copy_to_clipboard(auth_code)
                except BridgeError:
                    pass
            if send_desktop_notification(
                cand["guid"],
                headline,
                body,
                detail.get("thumbPath") or "",
                auth_code=auth_code,
            ):
                notified_sent += 1
                confirmed_updates[cand["guid"]] = int(cand["lastDateMs"])

    if confirmed_updates:
        try:
            def _merge_confirmed(cur: dict[str, Any]) -> bool:
                changed = False
                for k, v in confirmed_updates.items():
                    if v > int(cur.get(k) or 0):
                        cur[k] = v
                        changed = True
                return changed

            update_json_locked(NOTIFIED_FILE, _merge_confirmed)
        except Exception:
            pass

    emit({
        "ok": True,
        "chats": chats_out,
        "unreadCount": unread_chats,
        "muted": muted,
        "notifiedCount": notified_sent,
        "fetchedAt": int(time.time() * 1000),
    })


def cmd_messages(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    chat_guid = args.chat_guid.strip()
    if not chat_guid:
        fail("args", "Missing chat_guid")
    limit = max(1, min(int(args.limit), 60))
    # Never block opening a chat on a remote contacts sync if cache exists
    contacts = load_contacts_map(base_url, password, allow_network=not CONTACTS_CACHE_FILE.is_file())

    # POST /api/v1/message/query avoids BlueBubbles' slow per-message
    # attributedBody subprocess overhead (~25ms vs ~1.5s on GET chat/:guid/message).
    res = bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/message/query",
        json_body={
            "chatGuid": chat_guid,
            "limit": limit + 30,
            "offset": 0,
            "sort": "DESC",
            "with": ["attachment", "handle"],
        },
    )

    raw_rows = [r for r in (res.get("data") or []) if isinstance(r, dict)]

    # Separate tapbacks/reactions from normal messages
    tapback_rows: list[dict[str, Any]] = []
    normal_rows: list[dict[str, Any]] = []
    max_date = 0

    for row in raw_rows:
        date_ms = int(row.get("dateCreated") or 0)
        if date_ms > max_date:
            max_date = date_ms
        if row.get("associatedMessageType"):
            tapback_rows.append(row)
            continue
        if row.get("isSystemMessage"):
            continue
        normal_rows.append(row)

    # Reconcile tapbacks chronologically (oldest -> newest) per (target, sender)
    # so removals (-like) and reaction switches accurately reflect latest state.
    active_by_target: dict[str, dict[str, dict[str, Any]]] = {}
    for row in reversed(tapback_rows):
        parsed = parse_tapback_type(row.get("associatedMessageType"), row.get("associatedMessageEmoji"))
        if not parsed:
            continue
        base_type, is_remove, emoji = parsed
        assoc_guid = str(row.get("associatedMessageGuid") or "")
        target = re.sub(r"^(?:p:\d+/|bp:)", "", assoc_guid).strip()
        if not target:
            continue
        is_from_me = bool(row.get("isFromMe"))
        handle_obj = row.get("handle") if isinstance(row.get("handle"), dict) else {}
        sender_addr = str(handle_obj.get("address") or "").strip()
        if is_from_me:
            sender_key = "me"
            sender_display = "You"
        else:
            norm_addr = normalize_handle(sender_addr)
            sender_key = norm_addr or f"id:{row.get('handleId') or 'unknown'}"
            sender_display = resolve_name(sender_addr, contacts) if sender_addr else "Someone"

        bucket = active_by_target.setdefault(target, {})
        if is_remove:
            cur = bucket.get(sender_key)
            if cur and cur["type"] == base_type and (not emoji or cur.get("emoji") == emoji):
                bucket.pop(sender_key, None)
        else:
            bucket[sender_key] = {
                "type": base_type,
                "emoji": emoji,
                "sender": sender_display[:60],
                "fromMe": is_from_me,
            }

    # Index all fetched normal rows so inline replies resolve without extra HTTP calls
    rows_by_guid: dict[str, dict[str, Any]] = {}
    for row in normal_rows:
        rguid = str(row.get("guid") or "").strip()
        if rguid:
            rows_by_guid[rguid] = row

    # Keep latest `limit` messages, ordered oldest -> newest
    normal_rows = list(reversed(normal_rows[:limit]))

    # Bounded fallback fetch for inline replies pointing to messages outside the fetched window
    fetched_parents = 0
    for row in normal_rows:
        if fetched_parents >= 4:
            break
        raw_orig = str(row.get("threadOriginatorGuid") or "").strip()
        orig_guid = re.sub(r"^(?:p:\d+/|bp:)", "", raw_orig).strip()
        if not orig_guid or orig_guid in rows_by_guid:
            continue
        fetched_parents += 1
        try:
            enc_guid = urllib.parse.quote(orig_guid, safe="")
            parent_res = bb_json(
                base_url,
                password,
                "GET",
                f"/api/v1/message/{enc_guid}",
                query={"with": "attachment,handle"},
                timeout=5,
            )
            parent_data = parent_res.get("data")
            if isinstance(parent_data, dict):
                rows_by_guid[orig_guid] = parent_data
        except (BridgeError, Exception):
            pass

    def _build_reply_preview(orig_guid: str) -> dict[str, Any] | None:
        if not orig_guid:
            return None
        parent = rows_by_guid.get(orig_guid)
        if not isinstance(parent, dict):
            return None
        p_from_me = bool(parent.get("isFromMe"))
        p_handle = parent.get("handle") if isinstance(parent.get("handle"), dict) else {}
        p_addr = str(p_handle.get("address") or "").strip()
        p_sender = "You" if p_from_me else (resolve_name(p_addr, contacts) if p_addr else "Someone")
        p_text = clean_text(parent.get("text"))
        p_atts = visible_attachments(parent)
        if is_hidden_group_photo_action(parent) and not p_text:
            return None
        if not p_text and p_atts:
            p_text = format_attachment_summary(p_atts)
        if not p_text:
            p_text = "Message"
        return {
            "guid": orig_guid,
            "senderName": p_sender[:80],
            "text": p_text[:160],
            "isFromMe": p_from_me,
        }

    # Instant return: only attach already-cached thumbnails here; QML fetches
    # uncached thumbnails asynchronously in parallel via `fetch-thumbs`.
    messages_out: list[dict[str, Any]] = []

    for idx, row in enumerate(normal_rows):
        guid = str(row.get("guid") or f"msg-{idx}")
        text = clean_text(row.get("text"))
        if is_hidden_group_photo_action(row) and not text:
            continue
        is_from_me = bool(row.get("isFromMe"))
        date_ms = int(row.get("dateCreated") or 0)
        date_delivered_ms = int(row.get("dateDelivered") or 0)
        date_read_ms = int(row.get("dateRead") or 0)
        handle_obj = row.get("handle") if isinstance(row.get("handle"), dict) else {}
        sender_addr = str(handle_obj.get("address") or "").strip()
        sender_name = "" if is_from_me else resolve_name(sender_addr, contacts)

        raw_orig = str(row.get("threadOriginatorGuid") or "").strip()
        orig_guid = re.sub(r"^(?:p:\d+/|bp:)", "", raw_orig).strip()
        reply_to = _build_reply_preview(orig_guid) if orig_guid else None

        atts_out: list[dict[str, Any]] = []
        raw_atts = visible_attachments(row)
        for att in raw_atts[:6]:
            att_guid = str(att.get("guid") or "").strip()
            if not att_guid:
                continue
            att_name = sanitize_filename(att.get("transferName") or "attachment")
            att_mime = str(att.get("mimeType") or "")
            att_kind = classify_attachment(att_name, att_mime)
            img = att_kind == "image"
            thumb_path = find_cached_thumb(att_guid) if img else ""
            atts_out.append({
                "guid": att_guid,
                "name": att_name,
                "mimeType": att_mime,
                "totalBytes": int(att.get("totalBytes") or 0),
                "isImage": img,
                "kind": att_kind,
                "thumbPath": thumb_path,
            })

        if not text and not atts_out:
            continue

        by_sender = active_by_target.get(guid) or {}
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for entry in by_sender.values():
            key = (entry["type"], entry.get("emoji") or "")
            grouped.setdefault(key, []).append(entry)

        def _react_sort_key(item: tuple[tuple[str, str], list[dict[str, Any]]]) -> tuple[int, str]:
            rtype, remoji = item[0]
            try:
                return (TAPBACK_ORDER.index(rtype), remoji)
            except ValueError:
                return (len(TAPBACK_ORDER), remoji)

        react_list: list[dict[str, Any]] = []
        for (rtype, remoji), entries in sorted(grouped.items(), key=_react_sort_key):
            ordered_senders = [
                e["sender"]
                for e in sorted(entries, key=lambda x: (not x["fromMe"], x["sender"].lower()))
            ][:12]
            item_out: dict[str, Any] = {
                "type": rtype,
                "count": len(entries),
                "fromMe": any(e["fromMe"] for e in entries),
                "senders": ordered_senders,
            }
            if remoji:
                item_out["emoji"] = remoji
            react_list.append(item_out)

        msg_out: dict[str, Any] = {
            "guid": guid,
            "text": text[:2000],
            "isFromMe": is_from_me,
            "dateMs": date_ms,
            "dateDeliveredMs": date_delivered_ms,
            "dateReadMs": date_read_ms,
            "senderName": sender_name[:80],
            "attachments": atts_out,
            "reactions": react_list,
        }
        if reply_to:
            msg_out["replyTo"] = reply_to
        messages_out.append(msg_out)

    # Record chat as locally seen (and notified, so reading suppresses alerts)
    if max_date > 0:
        def _advance_watermark(cur: dict[str, Any]) -> bool:
            if max_date > int(cur.get(chat_guid) or 0):
                cur[chat_guid] = max_date
                return True
            return False

        try:
            update_json_locked(SEEN_FILE, _advance_watermark)
        except Exception:
            pass
        try:
            update_json_locked(NOTIFIED_FILE, _advance_watermark)
        except Exception:
            pass

    emit({
        "ok": True,
        "chatGuid": chat_guid,
        "messages": messages_out,
        "fetchedAt": int(time.time() * 1000),
    })


def cmd_fetch_thumbs(args: argparse.Namespace) -> None:
    """Download image thumbnails in parallel and stream one JSON line per result."""
    import concurrent.futures
    base_url, password = load_config()
    guids = [g.strip() for g in (args.guids or []) if g and g.strip()][:24]
    if not guids:
        sys.exit(0)

    def worker(guid: str) -> dict[str, Any]:
        path = ensure_thumb(base_url, password, guid)
        return {"guid": guid, "thumbPath": path, "ok": bool(path)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(worker, g) for g in guids]
        for fut in concurrent.futures.as_completed(futures):
            try:
                res = fut.result()
            except Exception:
                continue
            sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    prune_old_cache(
        ATTACHMENTS_DIR,
        max_files=MAX_ATTACHMENT_CACHE_FILES,
        max_total_bytes=MAX_ATTACHMENT_CACHE_BYTES,
    )
    sys.exit(0)


def build_multipart(
    fields: list[tuple[str, str]],
    file_field: str,
    filename: str,
    mime_type: str,
    file_bytes: bytes,
) -> tuple[bytes, str]:
    import uuid
    boundary = f"----OmarchyIMessage{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in fields:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    safe_name = filename.replace('"', "_").replace("\r", "").replace("\n", "")
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def send_text_request(
    base_url: str,
    password: str,
    chat_guid: str,
    text: str,
    *,
    reply_to: str = "",
    part_index: int = 0,
) -> dict[str, Any]:
    import uuid
    body: dict[str, Any] = {
        "chatGuid": chat_guid,
        "tempGuid": f"omarchy-{uuid.uuid4()}",
        "message": text,
        "method": "private-api",
    }
    if reply_to:
        body["selectedMessageGuid"] = reply_to
        body["partIndex"] = max(0, int(part_index))
    return bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/message/text",
        json_body=body,
        timeout=30,
    )


def send_attachment_request(
    base_url: str,
    password: str,
    chat_guid: str,
    file_path: Path,
    *,
    reply_to: str = "",
    part_index: int = 0,
) -> dict[str, Any]:
    import uuid
    if not file_path.is_file():
        fail("file", "Selected file does not exist")
    size = file_path.stat().st_size
    if size <= 0:
        fail("file", "Selected file is empty")
    if size > MAX_UPLOAD_BYTES:
        fail("file", f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")

    file_bytes = file_path.read_bytes()
    name = sanitize_filename(file_path.name, fallback="attachment")
    mime_type = guess_mime_type(name)

    fields = [
        ("chatGuid", chat_guid),
        ("tempGuid", f"omarchy-att-{uuid.uuid4()}"),
        ("name", name),
        ("method", "private-api"),
    ]
    if reply_to:
        fields.append(("selectedMessageGuid", reply_to))
        fields.append(("partIndex", str(max(0, int(part_index)))))

    body, ctype = build_multipart(
        fields=fields,
        file_field="attachment",
        filename=name,
        mime_type=mime_type,
        file_bytes=file_bytes,
    )
    return bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/message/attachment",
        raw_body=body,
        content_type=ctype,
        timeout=UPLOAD_TIMEOUT_SEC,
    )


def cmd_send(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    chat_guid = args.chat_guid.strip()
    text = (args.text or "").strip()
    file_arg = (args.file or "").strip()
    reply_to = (args.reply_to or "").strip()
    reply_part = max(0, int(args.reply_part or 0))

    if not chat_guid:
        fail("args", "Missing chat_guid")
    if not text and not file_arg:
        fail("args", "Nothing to send")

    sent_guids: list[str] = []
    sent_date_ms = 0
    if file_arg:
        att_reply = reply_to if not text else ""
        res_att = send_attachment_request(
            base_url,
            password,
            chat_guid,
            Path(file_arg).expanduser(),
            reply_to=att_reply,
            part_index=reply_part,
        )
        att_data = res_att.get("data") if isinstance(res_att.get("data"), dict) else {}
        if att_data.get("guid"):
            sent_guids.append(str(att_data["guid"]))
        sent_date_ms = max(sent_date_ms, int(att_data.get("dateCreated") or 0))

    if text:
        res_txt = send_text_request(
            base_url,
            password,
            chat_guid,
            text,
            reply_to=reply_to,
            part_index=reply_part,
        )
        txt_data = res_txt.get("data") if isinstance(res_txt.get("data"), dict) else {}
        if txt_data.get("guid"):
            sent_guids.append(str(txt_data["guid"]))
        sent_date_ms = max(sent_date_ms, int(txt_data.get("dateCreated") or 0))

    emit({"ok": True, "guids": sent_guids, "dateMs": sent_date_ms or int(time.time() * 1000)})


def send_reaction_request(
    base_url: str,
    password: str,
    chat_guid: str,
    message_guid: str,
    reaction: str,
    part_index: int = 0,
) -> dict[str, Any]:
    return bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/message/react",
        json_body={
            "chatGuid": chat_guid,
            "selectedMessageGuid": message_guid,
            "reaction": reaction,
            "partIndex": max(0, int(part_index)),
        },
        timeout=30,
    )


def cmd_react(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    chat_guid = (args.chat_guid or "").strip()
    message_guid = (args.message_guid or "").strip()
    raw_reaction = (args.reaction or "").strip().lower()
    part_index = max(0, int(args.part_index or 0))

    if not chat_guid:
        fail("args", "Missing chat_guid")
    if not message_guid:
        fail("args", "Missing message_guid")

    is_remove = bool(args.remove) or raw_reaction.startswith("-")
    base_type = raw_reaction[1:] if raw_reaction.startswith("-") else raw_reaction
    if base_type not in TAPBACK_ORDER:
        fail("args", f"Unsupported reaction: {raw_reaction}")

    api_reaction = f"-{base_type}" if is_remove else base_type
    res = send_reaction_request(base_url, password, chat_guid, message_guid, api_reaction, part_index)
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    emit({
        "ok": True,
        "chatGuid": chat_guid,
        "messageGuid": message_guid,
        "reaction": base_type,
        "removed": is_remove,
        "guid": str(data.get("guid") or ""),
        "dateMs": int(data.get("dateCreated") or 0) or int(time.time() * 1000),
    })


def parse_recipient_addresses(raw: str) -> list[str]:
    parts = re.split(r"[,;]+", raw or "")
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        norm = normalize_handle(part)
        if not norm:
            continue
        # Basic sanity check: either email-shaped or has >= 5 digits
        if "@" in norm:
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", norm):
                continue
        else:
            digits = re.sub(r"\D", "", norm)
            if len(digits) < 5 or len(digits) > 16:
                continue
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out[:20]


def find_existing_direct_chat(base_url: str, password: str, target_handle: str) -> dict[str, Any] | None:
    try:
        res = bb_json(
            base_url,
            password,
            "POST",
            "/api/v1/chat/query",
            json_body={"limit": 50, "offset": 0, "with": ["participants"], "sort": "lastmessage"},
            timeout=10,
        )
    except BridgeError:
        return None
    for row in res.get("data") or []:
        if not isinstance(row, dict):
            continue
        guid = str(row.get("guid") or "").strip()
        if not guid or ";+;" in guid or row.get("style") == 43:
            continue
        parts = row.get("participants") or []
        addrs = [normalize_handle(str(p.get("address") or "")) for p in parts if isinstance(p, dict)]
        cid = normalize_handle(str(row.get("chatIdentifier") or ""))
        if len(addrs) <= 1 and (target_handle in addrs or target_handle == cid):
            return row
    return None


def cmd_new_chat(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    addresses = parse_recipient_addresses(args.to)
    text = (args.text or "").strip()
    file_arg = (args.file or "").strip()
    service = "SMS" if str(args.service or "").strip().upper() == "SMS" else "iMessage"

    if not addresses:
        fail("args", "Enter a valid phone number or email address")
    if not text and not file_arg:
        fail("args", "Enter a message or attach a file")

    contacts = load_contacts_map(base_url, password, allow_network=not CONTACTS_CACHE_FILE.is_file())
    chat_guid = ""
    sent_guids: list[str] = []
    sent_date_ms = 0

    # Reuse an existing 1:1 thread if one already exists for this recipient
    if len(addresses) == 1:
        existing = find_existing_direct_chat(base_url, password, addresses[0])
        if existing and existing.get("guid"):
            chat_guid = str(existing["guid"]).strip()

    if chat_guid:
        if file_arg:
            res_att = send_attachment_request(base_url, password, chat_guid, Path(file_arg).expanduser())
            att_data = res_att.get("data") if isinstance(res_att.get("data"), dict) else {}
            if att_data.get("guid"):
                sent_guids.append(str(att_data["guid"]))
            sent_date_ms = max(sent_date_ms, int(att_data.get("dateCreated") or 0))
        if text:
            res_txt = send_text_request(base_url, password, chat_guid, text)
            txt_data = res_txt.get("data") if isinstance(res_txt.get("data"), dict) else {}
            if txt_data.get("guid"):
                sent_guids.append(str(txt_data["guid"]))
            sent_date_ms = max(sent_date_ms, int(txt_data.get("dateCreated") or 0))
    else:
        import uuid
        payload = {
            "addresses": addresses,
            "message": text,
            "method": "private-api",
            "service": service,
            "tempGuid": f"omarchy-new-{uuid.uuid4()}",
        }
        res_new = bb_json(
            base_url,
            password,
            "POST",
            "/api/v1/chat/new",
            json_body=payload,
            timeout=30,
        )
        chat_data = res_new.get("data") if isinstance(res_new.get("data"), dict) else {}
        chat_guid = str(chat_data.get("guid") or "").strip()
        if not chat_guid:
            fail("newChat", "BlueBubbles did not return a chat GUID")
        for m in chat_data.get("messages") or []:
            if isinstance(m, dict):
                if m.get("guid"):
                    sent_guids.append(str(m["guid"]))
                sent_date_ms = max(sent_date_ms, int(m.get("dateCreated") or 0))
        if file_arg:
            res_att = send_attachment_request(base_url, password, chat_guid, Path(file_arg).expanduser())
            att_data = res_att.get("data") if isinstance(res_att.get("data"), dict) else {}
            if att_data.get("guid"):
                sent_guids.append(str(att_data["guid"]))
            sent_date_ms = max(sent_date_ms, int(att_data.get("dateCreated") or 0))

    is_group = len(addresses) > 1 or ";+;" in chat_guid
    if is_group:
        names = [resolve_name(a, contacts) for a in addresses[:3]]
        title = ", ".join(names) + (f" +{len(addresses) - 3}" if len(addresses) > 3 else "")
        subtitle = f"{len(addresses)} people"
        handle = ""
    else:
        handle = addresses[0]
        title = resolve_name(handle, contacts)
        formatted = format_handle(handle)
        subtitle = formatted if title != formatted else ""

    now_ms = sent_date_ms or int(time.time() * 1000)
    fallback_preview = ""
    if file_arg:
        fname = sanitize_filename(Path(file_arg).name, fallback="attachment")
        fkind = classify_attachment(fname, guess_mime_type(fname))
        if fkind == "image":
            fallback_preview = "[Image]"
        elif fkind == "video":
            fallback_preview = "[Video]"
        else:
            fallback_preview = f"[{fname}]"
    emit({
        "ok": True,
        "guids": sent_guids,
        "dateMs": now_ms,
        "chat": {
            "index": 0,
            "guid": chat_guid,
            "title": title[:100],
            "subtitle": subtitle[:80],
            "handle": handle,
            "isGroup": is_group,
            "participantCount": len(addresses),
            "lastText": (text or fallback_preview or "[Attachment]")[:180],
            "lastDateMs": now_ms,
            "lastFromMe": True,
            "unread": False,
        },
    })


def cmd_contacts(_args: argparse.Namespace) -> None:
    base_url, password = load_config()
    contacts = load_contacts_map(base_url, password, allow_network=not CONTACTS_CACHE_FILE.is_file())
    items = [
        {
            "handle": handle,
            "name": name[:80],
            "displayHandle": format_handle(handle)[:80],
        }
        for handle, name in sorted(contacts.items(), key=lambda kv: kv[1].lower())
    ][:200]
    emit({"ok": True, "contacts": items})


def cmd_check(args: argparse.Namespace) -> None:
    import shutil
    import stat
    checks: dict[str, Any] = {
        "configPath": str(CONFIG_FILE),
        "configExists": CONFIG_FILE.is_file(),
        "configModeOk": False,
        "wlCopy": bool(shutil.which("wl-copy")),
        "wlPaste": bool(shutil.which("wl-paste")),
        "xdgOpen": bool(shutil.which("xdg-open")),
        "notifySend": bool(shutil.which("omarchy-notification-send")),
        "serverOk": False,
        "serverVersion": "",
        "privateApi": False,
        "helperConnected": False,
        "imessageAccount": "",
    }
    if CONFIG_FILE.is_file():
        mode = stat.S_IMODE(CONFIG_FILE.stat().st_mode)
        checks["configModeOk"] = (mode & 0o077) == 0

    try:
        base_url, password = load_config()
        checks["url"] = base_url
        info = bb_json(base_url, password, "GET", "/api/v1/server/info", timeout=8)
        data = info.get("data") if isinstance(info.get("data"), dict) else {}
        checks["serverOk"] = True
        checks["serverVersion"] = str(data.get("server_version") or "")
        checks["privateApi"] = bool(data.get("private_api"))
        checks["helperConnected"] = bool(data.get("helper_connected"))
        checks["imessageAccount"] = str(data.get("detected_imessage") or "")
    except BridgeError:
        checks["serverOk"] = False

    ok = checks["serverOk"] and checks["privateApi"] and checks["helperConnected"]
    if args.json:
        emit({"ok": ok, "checks": checks}, code=0 if ok else 1)

    print(f"config:      {'ok' if checks['configExists'] else 'missing'} ({checks['configPath']})"
          + ("" if (not checks["configExists"] or checks["configModeOk"]) else " [WARN: run chmod 600]"))
    print(f"BlueBubbles: {'ok' if checks['serverOk'] else 'FAILED'}"
          + (f" (v{checks['serverVersion']}, {checks.get('url', '')})" if checks["serverOk"] else ""))
    print(f"Private API: {'on' if checks['privateApi'] else 'OFF'} / helper {'connected' if checks['helperConnected'] else 'DISCONNECTED'}")
    print(f"tools:       wl-copy={'ok' if checks['wlCopy'] else 'missing'}, "
          f"wl-paste={'ok' if checks['wlPaste'] else 'missing'}, "
          f"xdg-open={'ok' if checks['xdgOpen'] else 'missing'}, "
          f"omarchy-notification-send={'ok' if checks['notifySend'] else 'missing'}")
    sys.exit(0 if ok else 1)


def cmd_open_attachment(args: argparse.Namespace) -> None:
    base_url, password = load_config()
    att_guid = args.att_guid.strip()
    if not att_guid:
        fail("args", "Missing attachment guid")
    safe_name = sanitize_filename(args.name or "attachment")
    ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    dest = ATTACHMENTS_DIR / f"full_{safe_guid_hash(att_guid)}_{safe_name}"
    if dest.is_file() and dest.stat().st_size > 0:
        try:
            os.utime(dest, None)
        except OSError:
            pass
    else:
        enc_guid = urllib.parse.quote(att_guid, safe="")
        raw, _ = bb_request(
            base_url,
            password,
            "GET",
            f"/api/v1/attachment/{enc_guid}/download",
            timeout=DOWNLOAD_TIMEOUT_SEC,
            max_bytes=MAX_DOWNLOAD_BYTES,
        )
        tmp = dest.with_suffix(dest.suffix + f".tmp.{os.getpid()}.{os.urandom(3).hex()}")
        tmp.write_bytes(raw)
        os.chmod(tmp, 0o600)
        tmp.replace(dest)
    prune_old_cache(
        ATTACHMENTS_DIR,
        max_files=MAX_ATTACHMENT_CACHE_FILES,
        max_total_bytes=MAX_ATTACHMENT_CACHE_BYTES,
    )
    emit({"ok": True, "path": str(dest)})


def _unescape_vcard(val: str) -> str:
    return (
        val.replace("\\n", " ")
        .replace("\\N", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _decode_vcard_value(raw_val: str, params_upper: str) -> str:
    val = raw_val
    if "ENCODING=QUOTED-PRINTABLE" in params_upper or ";QUOTED-PRINTABLE" in params_upper:
        import quopri
        try:
            val = quopri.decodestring(val.encode("utf-8", "ignore")).decode("utf-8", "replace")
        except Exception:
            pass
    return _unescape_vcard(val)


def parse_vcard_text(text: str) -> list[dict[str, Any]]:
    """Parse vCard 2.1/3.0/4.0 content into normalized contact records."""
    # Unfold RFC 2426 / 6350 folded lines (CRLF/LF followed by space or tab)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    unfolded = re.sub(r"\n[ \t]", "", normalized)

    records: list[dict[str, Any]] = []
    in_card = False
    cur: dict[str, Any] = {}

    for line in unfolded.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper == "BEGIN:VCARD":
            in_card = True
            cur = {"fn": "", "first": "", "last": "", "org": "", "phones": [], "emails": []}
            continue
        if upper == "END:VCARD":
            if in_card:
                display = clean_text(cur["fn"])[:80]
                first = clean_text(cur["first"])[:60]
                last = clean_text(cur["last"])[:60]
                org = clean_text(cur["org"])[:80]
                if not display:
                    display = f"{first} {last}".strip() or org
                if not first and not last and display:
                    parts = display.split(" ", 1)
                    first = parts[0][:60]
                    last = parts[1][:60] if len(parts) > 1 else ""
                phones = list(dict.fromkeys(cur["phones"]))
                emails = list(dict.fromkeys(cur["emails"]))
                if display and (phones or emails):
                    records.append({
                        "firstName": first,
                        "lastName": last,
                        "displayName": display,
                        "phoneNumbers": phones,
                        "emails": emails,
                    })
            in_card = False
            continue
        if not in_card or ":" not in line:
            continue

        header, raw_val = line.split(":", 1)
        # Strip optional vCard group prefix like item1.TEL
        if "." in header.split(";", 1)[0]:
            header = header.split(".", 1)[1]
        h_parts = header.split(";")
        prop = h_parts[0].strip().upper()
        params_upper = ";" + ";".join(p.strip().upper() for p in h_parts[1:])

        if prop == "FN":
            cur["fn"] = _decode_vcard_value(raw_val, params_upper)
        elif prop == "N":
            # N:Family;Given;Additional;Prefix;Suffix
            n_val = raw_val
            if "ENCODING=QUOTED-PRINTABLE" in params_upper or ";QUOTED-PRINTABLE" in params_upper:
                import quopri
                try:
                    n_val = quopri.decodestring(n_val.encode("utf-8", "ignore")).decode("utf-8", "replace")
                except Exception:
                    pass
            n_parts = n_val.split(";")
            last = _unescape_vcard(n_parts[0]) if len(n_parts) > 0 else ""
            first = _unescape_vcard(n_parts[1]) if len(n_parts) > 1 else ""
            if first or last:
                cur["first"] = first
                cur["last"] = last
        elif prop == "ORG":
            org_parts = [p for p in _decode_vcard_value(raw_val, params_upper).split(";") if p.strip()]
            if org_parts:
                cur["org"] = org_parts[0].strip()
        elif prop == "TEL":
            val = _decode_vcard_value(raw_val, params_upper)
            if val.lower().startswith("tel:"):
                val = val[4:]
            norm = normalize_handle(val)
            digits = re.sub(r"\D", "", norm)
            if norm and 5 <= len(digits) <= 16:
                cur["phones"].append(norm)
        elif prop == "EMAIL":
            val = _decode_vcard_value(raw_val, params_upper)
            if val.lower().startswith("mailto:"):
                val = val[7:]
            norm = normalize_handle(val)
            if norm and "@" in norm and re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", norm):
                cur["emails"].append(norm)

    return records


def import_vcard_file(vcf_path: Path, push_to_server: bool = False) -> dict[str, Any]:
    if not vcf_path.is_file():
        fail("file", "vCard file does not exist")
    size = vcf_path.stat().st_size
    if size <= 0:
        fail("file", "vCard file is empty")
    if size > MAX_VCARD_BYTES:
        fail("file", f"vCard file exceeds {MAX_VCARD_BYTES // (1024 * 1024)} MB limit")

    raw_bytes = vcf_path.read_bytes()
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", "replace")

    records = parse_vcard_text(text)
    if not records:
        fail("file", "No contacts with phone numbers or emails found in vCard")

    handle_map: dict[str, str] = {}
    for rec in records:
        name = rec["displayName"]
        for ph in rec["phoneNumbers"]:
            handle_map[ph] = name
        for em in rec["emails"]:
            handle_map[em] = name

    # Merge into prior imports instead of wiping them; newer vCards win on duplicates.
    def _merge_imported(cur: dict[str, Any]) -> bool:
        changed = False
        for k, v in handle_map.items():
            if cur.get(k) != v:
                cur[k] = v
                changed = True
        return changed

    update_json_locked(IMPORTED_CONTACTS_FILE, _merge_imported)
    CONTACTS_CACHE_FILE.unlink(missing_ok=True)

    pushed = False
    server_count = 0
    server_errors = 0
    if push_to_server:
        base_url, password = load_config()
        pushed = True
        batch_size = 50
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            res = bb_json(
                base_url,
                password,
                "POST",
                "/api/v1/contact",
                json_body=batch,
                timeout=30,
            )
            data = res.get("data")
            if isinstance(data, list):
                server_count += len(data)
            meta = res.get("metadata") if isinstance(res.get("metadata"), dict) else {}
            errs = meta.get("errors")
            if isinstance(errs, list):
                server_errors += len(errs)

    return {
        "ok": True,
        "contactsParsed": len(records),
        "handlesImported": len(handle_map),
        "pushedToServer": pushed,
        "serverCount": server_count,
        "serverErrors": server_errors,
    }


def cmd_import_vcard(args: argparse.Namespace) -> None:
    res = import_vcard_file(Path(args.vcf_file).expanduser(), push_to_server=bool(args.push_to_server))
    emit(res)


def _pick_file_portal(
    title: str = "Attach image or file",
    accept_label: str = "Attach",
    filter_specs: list[tuple[str, list[tuple[int, str]]]] | None = None,
) -> str | None:
    import uuid
    import gi  # type: ignore

    gi.require_version("Gio", "2.0")
    gi.require_version("GLib", "2.0")
    from gi.repository import Gio, GLib  # type: ignore

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    sender = bus.get_unique_name().lstrip(":").replace(".", "_")
    token = f"omarchy_imsg_{uuid.uuid4().hex[:12]}"
    expected_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

    loop = GLib.MainLoop()
    result: dict[str, Any] = {"done": False, "path": None}

    def on_response(_conn, _sender, _obj_path, _iface, _signal, params):
        code, results = params.unpack()
        if code == 0:
            uris = results.get("uris") or []
            if uris:
                parsed = urllib.parse.urlparse(uris[0])
                if parsed.scheme == "file":
                    result["path"] = urllib.parse.unquote(parsed.path)
        result["done"] = True
        loop.quit()

    sub_id = bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Request",
        "Response",
        expected_path,
        None,
        Gio.DBusSignalFlags.NO_MATCH_RULE,
        on_response,
    )

    # Safety timeout so a closed/broken portal never hangs forever
    def on_timeout():
        if not result["done"]:
            loop.quit()
        return False

    GLib.timeout_add_seconds(300, on_timeout)

    active_filters = filter_specs or ATTACHMENT_PORTAL_FILTERS
    filters = GLib.Variant("a(sa(us))", active_filters)
    options = {
        "handle_token": GLib.Variant("s", token),
        "multiple": GLib.Variant("b", False),
        "accept_label": GLib.Variant("s", accept_label),
        "filters": filters,
        "current_filter": GLib.Variant("(sa(us))", active_filters[0]),
    }
    try:
        bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.FileChooser",
            "OpenFile",
            GLib.Variant("(ssa{sv})", ("", title, options)),
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE,
            10000,
            None,
        )
        loop.run()
    finally:
        bus.signal_unsubscribe(sub_id)
    return result["path"]


def _pick_file_zenity(title: str = "Attach file", filter_args: list[str] | None = None) -> str | None:
    import subprocess
    cmd = ["zenity", "--file-selection", f"--title={title}"]
    if filter_args:
        cmd.extend(filter_args)
    else:
        cmd.extend(ATTACHMENT_ZENITY_FILTERS)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip().splitlines()[0]
    return None


def cmd_pick_vcard(args: argparse.Namespace) -> None:
    picked: str | None = None
    portal_err: str | None = None
    vcf_filters = [("vCard contacts", [(0, "*.vcf"), (0, "*.VCF")]), ("All files", [(0, "*")])]
    try:
        picked = _pick_file_portal(title="Import contacts (.vcf)", accept_label="Import", filter_specs=vcf_filters)
    except Exception as exc:
        portal_err = str(exc)
        try:
            picked = _pick_file_zenity(
                title="Import contacts (.vcf)",
                filter_args=["--file-filter=vCard contacts | *.vcf *.VCF", "--file-filter=All files | *"],
            )
        except FileNotFoundError:
            fail("picker", f"File chooser unavailable: {portal_err}")
    if not picked:
        emit({"ok": False, "cancelled": True})
    emit(import_vcard_file(Path(picked).expanduser(), push_to_server=bool(args.push_to_server)))


def _file_payload(path_str: str) -> dict[str, Any]:
    p = Path(path_str).expanduser().resolve()
    if not p.is_file():
        fail("file", "File does not exist")
    size = p.stat().st_size
    if size <= 0:
        fail("file", "Selected file is empty")
    if size > MAX_UPLOAD_BYTES:
        fail("file", f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
    mime_type = guess_mime_type(p.name)
    kind = classify_attachment(p.name, mime_type)
    return {
        "ok": True,
        "path": str(p),
        "name": sanitize_filename(p.name),
        "size": size,
        "mimeType": mime_type,
        "kind": kind,
        "isImage": kind == "image",
    }


def _extract_file_uri(raw: str) -> str | None:
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line in ("copy", "cut"):
            continue
        if line.startswith("file://"):
            parsed = urllib.parse.urlparse(line)
            candidate = urllib.parse.unquote(parsed.path)
            if Path(candidate).is_file():
                return candidate
    return None


def cmd_pick_file(_args: argparse.Namespace) -> None:
    picked: str | None = None
    portal_err: str | None = None
    try:
        picked = _pick_file_portal()
    except Exception as exc:
        portal_err = str(exc)
        try:
            picked = _pick_file_zenity()
        except FileNotFoundError:
            fail("picker", f"File chooser unavailable: {portal_err}")
    if not picked:
        emit({"ok": False, "cancelled": True})
    emit(_file_payload(picked))


def cmd_paste_clipboard(_args: argparse.Namespace) -> None:
    import subprocess
    try:
        types_proc = subprocess.run(
            ["wl-paste", "--list-types"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except FileNotFoundError:
        fail("clipboard", "wl-paste not installed")
    except subprocess.TimeoutExpired:
        fail("clipboard", "Clipboard timed out")

    types = [t.strip() for t in types_proc.stdout.splitlines() if t.strip()]
    for preferred in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        if preferred in types:
            raw_proc = subprocess.run(
                ["wl-paste", "--no-newline", "--type", preferred],
                capture_output=True,
                timeout=5,
                check=False,
            )
            if raw_proc.returncode == 0 and raw_proc.stdout:
                if len(raw_proc.stdout) > MAX_UPLOAD_BYTES:
                    fail("file", f"Clipboard image exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
                CLIPBOARD_DIR.mkdir(parents=True, exist_ok=True)
                ext = IMAGE_MIMES[preferred]
                dest = CLIPBOARD_DIR / f"clip-{int(time.time() * 1000)}{ext}"
                dest.write_bytes(raw_proc.stdout)
                os.chmod(dest, 0o600)
                prune_old_cache(CLIPBOARD_DIR, max_files=20)
                emit(_file_payload(str(dest)))

    for uri_mime in ("text/uri-list", "x-special/gnome-copied-files"):
        if uri_mime in types:
            uri_proc = subprocess.run(
                ["wl-paste", "--no-newline", "--type", uri_mime],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            candidate = _extract_file_uri(uri_proc.stdout)
            if candidate:
                emit(_file_payload(candidate))

    emit({"ok": False, "reason": "no-file"})


def cmd_set_alias(args: argparse.Namespace) -> None:
    handle = normalize_handle(args.handle)
    name = clean_text(args.name)[:80]
    if not handle:
        fail("args", "Missing handle")
    aliases = load_json_file(ALIASES_FILE)
    if name:
        aliases[handle] = name
    else:
        aliases.pop(handle, None)
    save_json_atomic(ALIASES_FILE, aliases)
    emit({"ok": True, "handle": handle, "name": name})


def cmd_set_muted(args: argparse.Namespace) -> None:
    val = str(args.state).strip().lower() in ("1", "true", "yes", "on")
    prefs = load_json_file(PREFS_FILE)
    prefs["muted"] = val
    try:
        save_json_atomic(PREFS_FILE, prefs)
    except OSError as exc:
        fail("prefs", str(exc))
    emit({"ok": True, "muted": val})


def cmd_copy_text(args: argparse.Namespace) -> None:
    text = str(args.text or "")
    if not text:
        fail("args", "Missing text to copy")
    copy_to_clipboard(text)
    if getattr(args, "notify", False):
        send_transient_notice("Copied to clipboard", text[:120])
    emit({"ok": True, "copied": True})


def cmd_copy_code(args: argparse.Namespace) -> None:
    explicit = str(getattr(args, "code", "") or "").strip()
    notify = bool(getattr(args, "notify", False))
    if explicit:
        if not _VALID_AUTH_CODE_RE.match(explicit):
            fail("args", "Invalid 2FA code")
        copy_to_clipboard(explicit)
        if notify:
            send_transient_notice("Copied 2FA code", explicit)
        emit({"ok": True, "code": explicit, "copied": True})

    base_url, password = load_config()
    contacts = load_contacts_map(base_url, password)
    max_age_min = max(0, int(getattr(args, "max_age_min", 15)))
    cutoff_ms = int((time.time() - max_age_min * 60) * 1000) if max_age_min > 0 else 0

    res = bb_json(
        base_url,
        password,
        "POST",
        "/api/v1/chat/query",
        json_body={
            "limit": 20,
            "offset": 0,
            "with": ["lastMessage", "participants"],
            "sort": "lastmessage",
        },
        timeout=CHAT_QUERY_TIMEOUT_SEC,
    )
    best: dict[str, Any] | None = None
    for row in res.get("data") or []:
        if not isinstance(row, dict) or row.get("isArchived"):
            continue
        last = row.get("lastMessage") if isinstance(row.get("lastMessage"), dict) else {}
        if not last or last.get("isFromMe"):
            continue
        date_ms = int(last.get("dateCreated") or 0)
        if cutoff_ms > 0 and date_ms > 0 and date_ms < cutoff_ms:
            continue
        text = clean_text(last.get("text"))
        code = extract_auth_code(text)
        if not code:
            continue
        if best is not None and date_ms <= best["dateMs"]:
            continue
        guid = str(row.get("guid") or "").strip()
        participants_raw = row.get("participants") or []
        addresses = [
            str(p.get("address") or "").strip()
            for p in participants_raw
            if isinstance(p, dict) and str(p.get("address") or "").strip()
        ]
        display_name = clean_text(row.get("displayName"))
        chat_id = str(row.get("chatIdentifier") or "").strip()
        primary_handle = addresses[0] if addresses else chat_id
        title = display_name or resolve_name(primary_handle, contacts)
        best = {
            "code": code,
            "chatGuid": guid,
            "sender": title,
            "dateMs": date_ms,
        }

    if best is None:
        if notify:
            send_transient_notice("No recent 2FA code", f"No code found in the last {max_age_min} min" if max_age_min > 0 else "No code found")
        emit({"ok": False, "reason": "no-code"})

    copy_to_clipboard(best["code"])
    if notify:
        detail = f"{best['code']} from {best['sender']}" if best["sender"] else best["code"]
        send_transient_notice("Copied 2FA code", detail)
    emit({"ok": True, "copied": True, **best})


class _Args:
    """Tiny Namespace stand-in so normal CLI calls skip importing argparse."""

    def __init__(self, **kw: Any) -> None:
        self.__dict__.update(kw)


_CLI_SPECS: dict[str, dict[str, Any]] = {
    "chats": {
        "func": "cmd_chats", "positionals": [],
        "options": {
            "--limit": ("int", 10),
            "--notify": ("flag", False),
            "--active-chat": ("str", ""),
            "--auto-copy-2fa": ("flag", False),
        },
    },
    "messages": {
        "func": "cmd_messages", "positionals": ["chat_guid"],
        "options": {"--limit": ("int", 30)},
    },
    "fetch-thumbs": {
        "func": "cmd_fetch_thumbs", "positionals": ["guids"], "nargs": "*", "options": {},
    },
    "send": {
        "func": "cmd_send", "positionals": ["chat_guid"],
        "options": {"--text": ("str", ""), "--file": ("str", ""), "--reply-to": ("str", ""), "--reply-part": ("int", 0)},
    },
    "react": {
        "func": "cmd_react", "positionals": ["chat_guid", "message_guid", "reaction"],
        "options": {"--remove": ("flag", False), "--part-index": ("int", 0)},
    },
    "new-chat": {
        "func": "cmd_new_chat", "positionals": [],
        "options": {"--to": ("str", None), "--text": ("str", ""), "--file": ("str", ""), "--service": ("str", "iMessage")},
        "required": ["--to"],
    },
    "contacts": {"func": "cmd_contacts", "positionals": [], "options": {}},
    "import-vcard": {
        "func": "cmd_import_vcard", "positionals": ["vcf_file"],
        "options": {"--push-to-server": ("flag", False)},
    },
    "pick-vcard": {
        "func": "cmd_pick_vcard", "positionals": [],
        "options": {"--push-to-server": ("flag", False)},
    },
    "check": {"func": "cmd_check", "positionals": [], "options": {"--json": ("flag", False)}},
    "open-attachment": {
        "func": "cmd_open_attachment", "positionals": ["att_guid"],
        "options": {"--name": ("str", "attachment")},
    },
    "pick-file": {"func": "cmd_pick_file", "positionals": [], "options": {}},
    "paste-clipboard": {"func": "cmd_paste_clipboard", "positionals": [], "options": {}},
    "copy-text": {
        "func": "cmd_copy_text", "positionals": ["text"],
        "options": {"--notify": ("flag", False)},
    },
    "copy-code": {
        "func": "cmd_copy_code", "positionals": [],
        "options": {"--code": ("str", ""), "--max-age-min": ("int", 15), "--notify": ("flag", False)},
    },
    "set-alias": {"func": "cmd_set_alias", "positionals": ["handle", "name"], "options": {}},
    "set-muted": {"func": "cmd_set_muted", "positionals": ["state"], "options": {}},
}


def _parse_args_fast(argv: list[str]) -> Any:
    """Parse the common, valid CLI forms without paying argparse's ~30ms build cost.

    Anything unusual (--help, unknown flags, bad types, wrong arity) returns None
    so main() falls back to argparse and keeps its exact usage/error behavior.
    """
    if not argv:
        return None
    spec = _CLI_SPECS.get(argv[0])
    if spec is None:
        return None
    ns = _Args(cmd=argv[0])
    opts = spec["options"]
    for name, (_kind, default) in opts.items():
        setattr(ns, name[2:].replace("-", "_"), default)

    pos: list[str] = []
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            pos.extend(argv[i + 1:])
            break
        if tok in ("-h", "--help"):
            return None
        if tok.startswith("--"):
            if "=" in tok:
                name, raw = tok.split("=", 1)
                if name not in opts:
                    return None
                kind = opts[name][0]
                if kind == "flag":
                    return None
                if kind == "int":
                    try:
                        val: Any = int(raw)
                    except ValueError:
                        return None
                else:
                    val = raw
            else:
                if tok not in opts:
                    return None
                kind = opts[tok][0]
                name = tok
                if kind == "flag":
                    val = True
                else:
                    i += 1
                    if i >= len(argv):
                        return None
                    raw = argv[i]
                    if kind == "int":
                        try:
                            val = int(raw)
                        except ValueError:
                            return None
                    else:
                        # Match argparse: a dash-prefixed value is an option, not a value.
                        if raw.startswith("-") and raw != "-":
                            return None
                        val = raw
            setattr(ns, name[2:].replace("-", "_"), val)
            i += 1
        elif tok.startswith("-") and tok != "-":
            return None
        else:
            pos.append(tok)
            i += 1

    for name in spec.get("required", ()):
        if getattr(ns, name[2:].replace("-", "_"), None) is None:
            return None
    pos_names = spec["positionals"]
    if spec.get("nargs") == "*":
        if len(pos_names) != 1:
            return None
        setattr(ns, pos_names[0], pos)
    else:
        if len(pos) != len(pos_names):
            return None
        for name, val in zip(pos_names, pos):
            setattr(ns, name, val)
    ns.func = globals()[spec["func"]]
    return ns


def _build_argparse_parser() -> Any:
    import argparse

    parser = argparse.ArgumentParser(prog="bridge.py")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_chats = sub.add_parser("chats")
    p_chats.add_argument("--limit", type=int, default=10)
    p_chats.add_argument("--notify", action="store_true")
    p_chats.add_argument("--active-chat", default="")
    p_chats.add_argument("--auto-copy-2fa", action="store_true")
    p_chats.set_defaults(func=cmd_chats)

    p_msgs = sub.add_parser("messages")
    p_msgs.add_argument("chat_guid")
    p_msgs.add_argument("--limit", type=int, default=30)
    p_msgs.set_defaults(func=cmd_messages)

    p_thumbs = sub.add_parser("fetch-thumbs")
    p_thumbs.add_argument("guids", nargs="*")
    p_thumbs.set_defaults(func=cmd_fetch_thumbs)

    p_send = sub.add_parser("send")
    p_send.add_argument("chat_guid")
    p_send.add_argument("--text", default="")
    p_send.add_argument("--file", default="")
    p_send.add_argument("--reply-to", default="")
    p_send.add_argument("--reply-part", type=int, default=0)
    p_send.set_defaults(func=cmd_send)

    p_react = sub.add_parser("react")
    p_react.add_argument("chat_guid")
    p_react.add_argument("message_guid")
    p_react.add_argument("reaction")
    p_react.add_argument("--remove", action="store_true")
    p_react.add_argument("--part-index", type=int, default=0)
    p_react.set_defaults(func=cmd_react)

    p_new = sub.add_parser("new-chat")
    p_new.add_argument("--to", required=True)
    p_new.add_argument("--text", default="")
    p_new.add_argument("--file", default="")
    p_new.add_argument("--service", default="iMessage")
    p_new.set_defaults(func=cmd_new_chat)

    p_contacts = sub.add_parser("contacts")
    p_contacts.set_defaults(func=cmd_contacts)

    p_import_vcf = sub.add_parser("import-vcard")
    p_import_vcf.add_argument("vcf_file")
    p_import_vcf.add_argument("--push-to-server", action="store_true")
    p_import_vcf.set_defaults(func=cmd_import_vcard)

    p_pick_vcf = sub.add_parser("pick-vcard")
    p_pick_vcf.add_argument("--push-to-server", action="store_true")
    p_pick_vcf.set_defaults(func=cmd_pick_vcard)

    p_check = sub.add_parser("check")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=cmd_check)

    p_open = sub.add_parser("open-attachment")
    p_open.add_argument("att_guid")
    p_open.add_argument("--name", default="attachment")
    p_open.set_defaults(func=cmd_open_attachment)

    p_pick = sub.add_parser("pick-file")
    p_pick.set_defaults(func=cmd_pick_file)

    p_paste = sub.add_parser("paste-clipboard")
    p_paste.set_defaults(func=cmd_paste_clipboard)

    p_copy_text = sub.add_parser("copy-text")
    p_copy_text.add_argument("text")
    p_copy_text.add_argument("--notify", action="store_true")
    p_copy_text.set_defaults(func=cmd_copy_text)

    p_copy_code = sub.add_parser("copy-code")
    p_copy_code.add_argument("--code", default="")
    p_copy_code.add_argument("--max-age-min", type=int, default=15)
    p_copy_code.add_argument("--notify", action="store_true")
    p_copy_code.set_defaults(func=cmd_copy_code)

    p_alias = sub.add_parser("set-alias")
    p_alias.add_argument("handle")
    p_alias.add_argument("name")
    p_alias.set_defaults(func=cmd_set_alias)

    p_mute = sub.add_parser("set-muted")
    p_mute.add_argument("state")
    p_mute.set_defaults(func=cmd_set_muted)
    return parser


def main(argv: list[str] | None = None) -> None:
    args_in = list(sys.argv[1:] if argv is None else argv)
    args = _parse_args_fast(args_in)
    if args is None:
        args = _build_argparse_parser().parse_args(args_in)
    try:
        args.func(args)
    except BridgeError as err:
        emit({"ok": False, "error": err.code_key, "detail": err.detail[:300]}, code=err.exit_code)


if __name__ == "__main__":
    main()
