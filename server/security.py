"""Security primitives for the LitMap collaborative backend.

- Role tokens are random 256-bit secrets; only their SHA-256 hashes are stored.
- Room codes are random 6-8 digit numbers (never sequential / repeated patterns)
  and unique among all rooms ever created.
- A small in-memory sliding-window rate limiter protects the join endpoint from
  brute-force attempts against room codes.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

ROOM_CODE_MIN = 6
ROOM_CODE_MAX = 8


def new_token() -> str:
    """Create a new raw role token (returned to the browser exactly once)."""
    return "ltm_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a raw token; only the hash is persisted in SQLite."""
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def new_project_id() -> str:
    """Random project id, e.g. P3F9A2C41B8E7."""
    return "P" + secrets.token_hex(6).upper()


def is_valid_code_format(code: str) -> bool:
    """True for a digit string of 6 to 8 characters."""
    s = str(code or "").strip()
    return s.isdigit() and ROOM_CODE_MIN <= len(s) <= ROOM_CODE_MAX


def _is_trivial_code(code: str) -> bool:
    """Reject predictable patterns: repeated digits, +-1 runs, alternating digits."""
    if len(set(code)) == 1:
        return True
    diffs = [int(code[i + 1]) - int(code[i]) for i in range(len(code) - 1)]
    if abs(diffs[0]) == 1 and all(d == diffs[0] for d in diffs):
        return True
    if all(code[i] == code[i % 2] for i in range(len(code))):
        return True
    return False


def generate_room_code(conn, max_attempts: int = 100) -> str:
    """Generate a unique random 6-8 digit room code (non-sequential)."""
    for _ in range(max_attempts):
        length = ROOM_CODE_MIN + secrets.randbelow(ROOM_CODE_MAX - ROOM_CODE_MIN + 1)
        first = str(1 + secrets.randbelow(9))
        rest = "".join(str(secrets.randbelow(10)) for _ in range(length - 1))
        code = first + rest
        if _is_trivial_code(code):
            continue
        exists = conn.execute("SELECT 1 FROM rooms WHERE code = ?", (code,)).fetchone()
        if exists:
            continue
        return code
    raise RuntimeError("Could not generate a unique room code")


class RateLimiter:
    """In-memory sliding-window limiter (per-process; good enough for one worker)."""

    def __init__(self, max_attempts: int = 10, window_seconds: int = 60):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> Tuple[bool, int]:
        """Record an attempt for key. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            cutoff = now - self.window_seconds
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_attempts:
                retry = max(1, int(self.window_seconds - (now - q[0])) + 1)
                return False, retry
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
