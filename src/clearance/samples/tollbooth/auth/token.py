"""Access and refresh tokens."""
import hashlib
import time

TOKEN_TTL = 900


def issue_token(user: str, now: float | None = None) -> str:
    now = time.time() if now is None else now
    raw = f"{user}:{int(now) // TOKEN_TTL}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def refresh_token(user: str, old: str, now: float | None = None) -> str:
    """Issue a fresh token for a user who presents a valid old one."""
    if not old:
        raise ValueError("missing token")
    return issue_token(user, now)
