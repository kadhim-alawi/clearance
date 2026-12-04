import json
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

from clearance.engine import Engine, Settings, VirtualClock
from clearance.indexer import IndexOptions, index_repo
from clearance.paths import find_repo
from clearance.sample import build_sample
from clearance.store import DbThread


@pytest.fixture(scope="session")
def sample_repo(tmp_path_factory) -> Path:
    return build_sample(tmp_path_factory.mktemp("sample") / "tollbooth")


@pytest.fixture
def engine(sample_repo):
    dbt = DbThread(":memory:")
    dbt.call(lambda db: index_repo(db, sample_repo, IndexOptions(since="", salt="t")))
    eng = Engine(dbt, Settings(), VirtualClock(datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)))
    yield eng
    dbt.close()


def http(url, body=None, token="", headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method or ("POST" if body is not None else "GET"),
                                 headers={"Content-Type": "application/json", "X-Clearance-Token": token, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def live(tmp_path):
    """A real daemon on a loopback port, owning a directory store inside a real git repository."""
    import uvicorn
    from clearance.daemon import Daemon, free_port, write_daemon_file
    root = build_sample(tmp_path / "tollbooth")
    repo = find_repo(root)
    repo.home.mkdir(parents=True, exist_ok=True)
    dbt = DbThread(str(repo.store))
    dbt.call(lambda db: index_repo(db, root, IndexOptions(since="", salt="t")))
    d = Daemon(str(repo.store), repo=repo, engine=Engine(dbt, Settings()))
    port = free_port(7600)
    write_daemon_file(repo, port, d.token)
    server = uvicorn.Server(uvicorn.Config(d.app, host="127.0.0.1", port=port, log_level="error", access_log=False))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)

    class Live:
        url = f"http://127.0.0.1:{port}"
        token = d.token
        daemon = d

        def __init__(self):
            self.root, self.repo = root, repo

        def get(self, path):
            return http(self.url + path, token=self.token)

        def post(self, path, body, token=None, headers=None):
            return http(self.url + path, body, token=self.token if token is None else token, headers=headers)

    yield Live()
    server.should_exit = True
    th.join(timeout=5)
    dbt.close()
