"""The Relate store and the single thread that owns it.

Relate allows one writable open of a store, and its Python client allows a
connection on one thread only. Clearance turns both limits into a design: one
thread owns the only connection and runs every unit of work in turn. That also
serialises check-and-grant, so the write-skew case Relate does not detect
cannot arise.
"""
from __future__ import annotations

import queue
import threading
import time
from concurrent.futures import Future
from importlib import resources
from typing import Any, Callable

import relate

_STATEMENTS: dict[str, str] = {}


def statement(name: str, **template: int) -> str:
    """Load a named statement from the cypher/ directory.

    The only template values are integers (the hop radius), validated here,
    because Cypher cannot take a variable-length bound as a parameter.
    User text is never interpolated; it always travels as a parameter.
    """
    if name not in _STATEMENTS:
        _STATEMENTS[name] = (resources.files("clearance") / "cypher" / f"{name}.cypher").read_text()
    text = _STATEMENTS[name]
    for key, value in template.items():
        if not isinstance(value, int) or not 1 <= value <= 4:
            raise ValueError(f"{key} must be an integer from 1 to 4")
        text = text.replace("{" + key + "}", str(value))
    return text


def split_statements(text: str) -> list[str]:
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("//")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


class Db:
    """A thin wrapper over one Relate connection. Use from one thread only."""

    def __init__(self, database: str, read_only: bool = False):
        self.database = database
        self.read_only = read_only
        self.conn = relate.connect(database, read_only=read_only)
        self.cur = self.conn.cursor()
        self.timings: list[tuple[str, float]] = []

    def run(self, cypher: str, params: dict | None = None, name: str = "") -> list[dict]:
        t = time.perf_counter()
        self.cur.execute(cypher, params or {})
        try:
            rows = self.cur.fetchall()
        except relate.Error:
            rows = []
        if name:
            self.timings.append((name, time.perf_counter() - t))
            if len(self.timings) > 5000:
                del self.timings[:2500]
        return [dict(r) for r in rows]

    def named(self, name: str, params: dict | None = None, **template: int) -> list[dict]:
        return self.run(statement(name, **template), params, name=name)

    def script(self, name: str, params: dict | None = None) -> None:
        for s in split_statements(statement(name)):
            self.run(s, params if "$" in s else None)

    def transaction(self, fn: Callable[["Db"], Any]) -> Any:
        """Run fn in one explicit transaction; roll back on any error."""
        self.conn.autocommit = False
        try:
            result = fn(self)
            self.conn.commit()
            return result
        except BaseException:
            try:
                self.conn.rollback()
            except relate.Error:
                pass
            raise
        finally:
            self.conn.autocommit = True

    def close(self) -> None:
        try:
            self.conn.close()
        except relate.Error:
            pass


def ensure_schema(db: Db) -> None:
    db.script("schema")


class DbThread:
    """Owns the only writable connection; runs submitted work one item at a time."""

    def __init__(self, database: str):
        self.database = database
        self._q: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self.db: Db | None = None
        self._thread = threading.Thread(target=self._loop, name="relate-db", daemon=True)
        self._thread.start()
        self._ready.wait()
        if self._error:
            raise self._error

    def _loop(self) -> None:
        try:
            self.db = Db(self.database)
            ensure_schema(self.db)
        except BaseException as e:  # surfaced to the constructor
            self._error = e
            self._ready.set()
            return
        self._ready.set()
        while True:
            item = self._q.get()
            if item is None:
                break
            fn, fut = item
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn(self.db))
            except BaseException as e:
                fut.set_exception(e)
        self.db.close()

    def submit(self, fn: Callable[[Db], Any]) -> Future:
        fut: Future = Future()
        self._q.put((fn, fut))
        return fut

    def call(self, fn: Callable[[Db], Any], timeout: float = 30) -> Any:
        return self.submit(fn).result(timeout)

    def close(self) -> None:
        self._q.put(None)
        self._thread.join(timeout=10)
