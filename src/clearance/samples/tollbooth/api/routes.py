"""HTTP routes."""
from api.session import SessionStore

store = SessionStore()


def login(user: str) -> dict:
    return {"token": store.open(user)}


def refresh(token: str) -> dict:
    return {"token": store.renew(token)}
