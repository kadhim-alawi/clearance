"""Server-side sessions."""
from auth.token import issue_token, refresh_token


class SessionStore:
    def __init__(self):
        self._sessions: dict[str, dict] = {}

    def open(self, user: str) -> str:
        token = issue_token(user)
        self._sessions[token] = {"user": user}
        return token

    def renew(self, token: str) -> str:
        session = self._sessions.pop(token)
        fresh = refresh_token(session["user"], token)
        self._sessions[fresh] = session
        return fresh

    def close(self, token: str) -> None:
        self._sessions.pop(token, None)
