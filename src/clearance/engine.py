"""The decision engine: verdicts, claims and the event log.

Every verdict comes from one Cypher statement (cypher/check.cypher). The
reason an agent reads is rendered from the same rows that decided the verdict,
so the explanation cannot disagree with the decision.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import relate

from .store import Db, DbThread, statement

VERDICTS = ("CLEAR", "ADVISORY", "HOLD")
EXIT_CODES = {"CLEAR": 0, "ADVISORY": 3, "HOLD": 4}


@dataclass
class Settings:
    radius: int = 2               # hops the verdict walks
    ttl_minutes: int = 30         # claim lifetime, renewed by activity
    advisory_window_s: int = 120  # a retry within this window acknowledges an advisory
    min_co_change: int = 5        # shared commits before history couples two files

    def as_dict(self) -> dict:
        return dict(self.__dict__)


class Clock:
    """Wall-clock time. The simulator swaps in a virtual clock for determinism."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class VirtualClock(Clock):
    def __init__(self, start: datetime, step: timedelta = timedelta(seconds=1)):
        self.t = start
        self.step = step

    def now(self) -> datetime:
        self.t += self.step
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += timedelta(seconds=seconds)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --------------------------------------------------------------------------- reasons

def hop_phrase(edge: dict) -> str:
    why = edge.get("why") or []
    co = edge.get("co") or 0
    if "import" in why:
        text = f"{edge['from']} imports {edge['to']}"
        if co:
            text += f", {co} shared commits"
        return text
    return f"{edge['from']} and {edge['to']} changed together in {co} commits, no import"


def short_time(stamp: str | None) -> str:
    if not stamp:
        return "unknown"
    m = re.search(r"T(\d\d:\d\d)", stamp)
    return (m.group(1) + " UTC") if m else stamp


def render_reason(d: dict) -> str:
    """The text an agent reads. About 60 to 120 tokens; written to be acted on."""
    v, path = d["verdict"], d["path"]
    if v == "CLEAR":
        return ""
    lines = [f"{v} {path}"]
    held = d.get("held_by")
    if held:
        lines.append(f"{held['agent']} holds {path} itself.")
        lines.append(f"Their intent: {held.get('intent') or 'not stated'}. Claim expires {short_time(held.get('expires_at'))}.")
    else:
        for i, n in enumerate(d.get("nearby", [])[:3]):
            hops = n["hops"]
            chain = "; ".join(hop_phrase(e) for e in n.get("edges", []))
            lines.append(f"{n['agent']} holds {n['file']} ({hops} hop{'s' if hops != 1 else ''}: {chain})")
            if i == 0:
                mode = " (interface change)" if n.get("mode") == "interface" else ""
                lines.append(f"Their intent{mode}: {n.get('intent') or 'not stated'}. Claim expires {short_time(n.get('expires_at'))}.")
    if v == "HOLD":
        lines.append("Options: work on another file, call traffic to see free areas, or wait for the claim to be released.")
    else:
        lines.append("Proceed with care: re-read the coupled file first. Retry the same edit to acknowledge and continue.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- engine

@dataclass
class Decision:
    verdict: str
    allowed: bool
    path: str
    session: str
    agent: str
    mode: str
    held_by: dict | None = None
    nearby: list = field(default_factory=list)
    claim: str | None = None
    acknowledged: bool = False
    renewed: bool = False
    unindexed: bool = False
    reason: str = ""
    seq: int | None = None
    gseq: int | None = None
    at: str = ""
    ms: float = 0.0
    query: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


class Engine:
    def __init__(self, dbt: DbThread, settings: Settings | None = None, clock: Clock | None = None):
        self.dbt = dbt
        self.settings = settings or Settings()
        self.clock = clock or Clock()
        self._listeners: list[Callable[[dict], None]] = []
        self._lock = threading.Lock()
        self.latencies: list[float] = []
        self.counts = {"CLEAR": 0, "ADVISORY": 0, "HOLD": 0}
        self.gseq = self.dbt.call(lambda db: db.run(
            "MATCH (e:Event) RETURN coalesce(max(e.gseq), 0) AS g")[0]["g"])
        swept = self.sweep()
        if swept:
            self._emit({"type": "sweep", "released": swept})

    # -- plumbing ---------------------------------------------------------
    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _emit(self, msg: dict) -> None:
        for fn in list(self._listeners):
            try:
                fn(msg)
            except Exception:
                pass

    def _now(self) -> str:
        return iso(self.clock.now())

    def _next_gseq(self) -> int:
        self.gseq += 1
        return self.gseq

    def _event(self, db: Db, session: str, kind: str, now: str, path: str | None = None,
               verdict: str | None = None, tool: str | None = None,
               evidence: Any = None, blocked_by: str | None = None) -> tuple[int, int]:
        g = self._next_gseq()
        rows = db.named("event", {
            "session": session, "gseq": g, "kind": kind, "verdict": verdict, "path": path,
            "now": now, "tool": tool, "blocked_by": blocked_by,
            "evidence": json.dumps(evidence, sort_keys=True) if evidence is not None else None,
        })
        return rows[0]["seq"], g

    def _ensure_session(self, db: Db, session: str, now: str, agent: str | None = None,
                        kind: str = "agent", worktree: str = "", branch: str = "") -> dict:
        found = db.run("MATCH (s:Session {id: $id}) RETURN s.agent AS agent, s.slot AS slot", {"id": session})
        if found:
            db.run("MATCH (s:Session {id: $id}) SET s.last_seen = datetime($now), s.ended_at = null",
                   {"id": session, "now": now})
            return found[0]
        n = db.run("MATCH (s:Session) RETURN count(s) AS n")[0]["n"]
        rows = db.named("session_upsert", {
            "id": session, "agent": agent or f"agent-{n + 1}", "kind": kind,
            "worktree": worktree, "branch": branch, "now": now, "slot": n % 6,
        })
        return rows[0]

    def _ensure_file(self, db: Db, path: str) -> bool:
        """True if the file was unknown to the graph and has just been added."""
        if db.run("MATCH (f:File {path: $p}) RETURN f.path AS p", {"p": path}):
            return False
        db.run("""MERGE (f:File {path: $p})
                  ON CREATE SET f.name = $name, f.lang = '', f.symbols = $p, f.unindexed = true, f.deleted = false""",
               {"p": path, "name": path.rsplit("/", 1)[-1]})
        return True

    # -- sessions ----------------------------------------------------------
    def register(self, session: str, agent: str | None = None, kind: str = "agent",
                 worktree: str = "", branch: str = "") -> dict:
        def work(db: Db) -> dict:
            now = self._now()
            fresh = not db.run("MATCH (s:Session {id: $id}) RETURN s.id AS id", {"id": session})
            info = self._ensure_session(db, session, now, agent, kind, worktree, branch)
            if worktree or branch:
                db.run("MATCH (s:Session {id: $id}) SET s.worktree = $w, s.branch = $b",
                       {"id": session, "w": worktree, "b": branch})
            seq, g = self._event(db, session, "register" if fresh else "resume", now)
            return {"session": session, "agent": info["agent"], "slot": info["slot"],
                    "seq": seq, "gseq": g, "at": now}
        out = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "session", **out})
        return out

    def end_session(self, session: str) -> dict:
        def work(db: Db) -> dict:
            now = self._now()
            if not db.run("MATCH (s:Session {id: $id}) RETURN s.id AS id", {"id": session}):
                return {"session": session, "released": []}
            released = db.named("release", {"session": session, "paths": None, "now": now, "actor": "session-end"})
            db.named("session_end", {"id": session, "now": now})
            seq, g = self._event(db, session, "land", now, evidence={"released": [r["file"] for r in released]})
            return {"session": session, "released": released, "seq": seq, "gseq": g, "at": now}
        out = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "land", **out})
        return out

    def find_session_by_worktree(self, worktree: str) -> str | None:
        rows = self.dbt.call(lambda db: db.run(
            """MATCH (s:Session) WHERE s.worktree = $w AND s.ended_at IS NULL
               RETURN s.id AS id ORDER BY s.last_seen DESC LIMIT 1""", {"w": worktree}))
        return rows[0]["id"] if rows else None

    # -- the core: check and grant --------------------------------------------
    def request(self, session: str, path: str, mode: str = "edit", intent: str | None = None,
                tool: str | None = None, grant: bool = True) -> Decision:
        """Decide whether session may edit path now, and grant a claim if so.

        Verdict, grant and event commit together in one transaction or not at all.
        """
        if mode not in ("edit", "interface"):
            mode = "edit"
        radius = self.settings.radius
        check_cypher = statement("check", radius=radius)

        def work(db: Db) -> Decision:
            t0 = time.perf_counter()
            now = self._now()
            self._sweep(db, now)
            info = self._ensure_session(db, session, now)
            # Intent and mode from the session's flight plan apply when the edit gives none.
            plan = db.run("""MATCH (s:Session {id: $id}) RETURN s.intent AS intent, s.mode AS mode""", {"id": session})
            plan_intent = plan[0]["intent"] if plan else None
            eff_intent = intent or plan_intent
            eff_mode = "interface" if (mode == "interface" or (plan and plan[0]["mode"] == "interface")) else "edit"
            unindexed = self._ensure_file(db, path)
            params = {"path": path, "session": session, "mode": eff_mode}
            row = db.run(check_cypher, params, name="check")[0]
            d = Decision(verdict=row["verdict"], allowed=False, path=path, session=session,
                         agent=info["agent"], mode=eff_mode, held_by=row["held_by"],
                         nearby=row["nearby"] or [], unindexed=unindexed, at=now,
                         query={"name": "check", "cypher": check_cypher, "params": params})
            evidence = {"held_by": d.held_by, "nearby": d.nearby}
            if d.verdict == "ADVISORY" and grant:
                acked = db.run(
                    """MATCH (s:Session {id: $session})-[:EMITTED]->(e:Event)
                       WHERE e.kind = 'check' AND e.verdict = 'ADVISORY' AND e.file = $path
                         AND e.at >= datetime($now) - duration({seconds: $win})
                       RETURN count(e) AS n""",
                    {"session": session, "path": path, "now": now, "win": self.settings.advisory_window_s})
                d.acknowledged = acked[0]["n"] > 0
            if row["mine"]:
                db.named("renew", {"path": path, "session": session, "mode": eff_mode,
                                   "intent": intent, "now": now, "ttl": self.settings.ttl_minutes})
                d.claim, d.renewed, d.allowed = row["mine"], True, True
                kind = "renew"
            elif grant and (d.verdict == "CLEAR" or d.acknowledged):
                claim_id = "c-" + uuid.uuid4().hex[:10]
                try:
                    db.named("grant", {"session": session, "path": path, "claim": claim_id,
                                       "mode": eff_mode, "intent": eff_intent, "now": now,
                                       "ttl": self.settings.ttl_minutes})
                    d.claim, d.allowed = claim_id, True
                    kind = "acknowledged" if d.acknowledged else "grant"
                except relate.IntegrityError:
                    # Another session won the file between check and grant: report HOLD.
                    d.verdict, d.allowed, kind = "HOLD", False, "check"
            else:
                kind = "check"
                d.allowed = d.verdict == "CLEAR"  # check-only requests grant nothing
            blocked_by = None
            if d.verdict != "CLEAR":
                blocked_by = (d.held_by or {}).get("claim") or (d.nearby[0]["claim"] if d.nearby else None)
            d.seq, d.gseq = self._event(db, session, kind, now, path=path, verdict=d.verdict,
                                        tool=tool, evidence=evidence, blocked_by=blocked_by)
            d.reason = "" if d.allowed else render_reason(d.as_dict())
            d.ms = (time.perf_counter() - t0) * 1000
            return d

        d = self.dbt.call(lambda db: db.transaction(work))
        with self._lock:
            self.counts[d.verdict] = self.counts.get(d.verdict, 0) + 1
            self.latencies.append(d.ms)
            if len(self.latencies) > 5000:
                del self.latencies[:2500]
        self._emit({"type": "verdict", **d.as_dict(), "query": {"name": "check", "params": d.query["params"]}})
        return d

    def post_edit(self, session: str, path: str, tool: str | None = None) -> dict:
        """Record an edit after the fact. An edit to a file the session never cleared is a violation."""
        def work(db: Db) -> dict:
            now = self._now()
            self._ensure_session(db, session, now)
            self._ensure_file(db, path)
            held = db.run("MATCH (c:Active {file: $p}) WHERE c.session = $s RETURN c.id AS id",
                          {"p": path, "s": session})
            kind = "edit" if held else "violation"
            seq, g = self._event(db, session, kind, now, path=path, tool=tool)
            if held:
                db.named("renew", {"path": path, "session": session, "mode": "edit", "intent": None,
                                   "now": now, "ttl": self.settings.ttl_minutes})
            return {"session": session, "path": path, "kind": kind, "seq": seq, "gseq": g, "at": now}
        out = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "edit", **out})
        return out

    # -- releasing -----------------------------------------------------------
    def _sweep(self, db: Db, now: str) -> list[dict]:
        rows = db.named("sweep", {"now": now})
        for r in rows:
            self._event(db, r["session"], "expire", now, path=r["file"])
        return rows

    def sweep(self) -> list[dict]:
        rows = self.dbt.call(lambda db: db.transaction(lambda d: self._sweep(d, self._now())))
        if rows:
            self._emit({"type": "sweep", "released": rows})
        return rows

    def release(self, session: str, paths: list[str] | None = None, actor: str = "session") -> list[dict]:
        def work(db: Db) -> list[dict]:
            now = self._now()
            rows = db.named("release", {"session": session, "paths": paths, "now": now, "actor": actor})
            if rows:
                self._event(db, session, "release", now, evidence={"released": [r["file"] for r in rows], "actor": actor})
            return rows
        rows = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "release", "session": session, "released": rows})
        return rows

    def release_claim(self, claim: str, actor: str = "human") -> list[dict]:
        def work(db: Db) -> list[dict]:
            now = self._now()
            rows = db.named("release_claim", {"claim": claim, "now": now, "actor": actor})
            for r in rows:
                self._event(db, r["session"], "override" if actor == "human" else "release", now,
                            path=r["file"], evidence={"claim": claim, "actor": actor})
            return rows
        rows = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "release", "released": rows, "actor": actor})
        return rows

    # -- reading --------------------------------------------------------------
    def radius(self, path: str, hops: int | None = None) -> list[dict]:
        h = max(1, min(4, int(hops or self.settings.radius)))
        return self.dbt.call(lambda db: db.named("radius", {"path": path}, radius=h))

    def traffic(self, session: str) -> list[dict]:
        return self.dbt.call(lambda db: db.named("traffic", {"session": session}, radius=self.settings.radius))

    def why_held(self, session: str) -> list[dict]:
        return self.dbt.call(lambda db: db.named("why_held", {"session": session}))

    def flight_plan(self, session: str, text: str, mode: str = "edit",
                    paths: list[str] | None = None, k: int = 5) -> dict:
        """Record a session's intent, resolve it to files, and preview each file's verdict."""
        mode = mode if mode in ("edit", "interface") else "edit"
        words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 2 and w not in STOPWORDS]
        q = " OR ".join(dict.fromkeys(words)) or "none"
        check_cypher = statement("check", radius=self.settings.radius)

        def work(db: Db) -> dict:
            now = self._now()
            self._ensure_session(db, session, now)
            targets = db.named("flight_plan", {"q": q, "k": k}) if words else []
            chosen = list(dict.fromkeys((paths or []) + [t["target"] for t in targets]))
            intent_id = "i-" + uuid.uuid4().hex[:10]
            db.run("""MATCH (s:Session {id: $session})
                      SET s.intent = $text, s.mode = $mode
                      CREATE (s)-[:DECLARED]->(:Intent {id: $id, text: $text, mode: $mode, created_at: datetime($now)})""",
                   {"session": session, "text": text, "mode": mode, "id": intent_id, "now": now})
            score = {t["target"]: t["score"] for t in targets}
            db.run("""UNWIND $rows AS r MATCH (i:Intent {id: $id}), (f:File {path: r.path})
                      CREATE (i)-[:TARGETS {score: r.score, via: r.via}]->(f)""",
                   {"id": intent_id, "rows": [{"path": p, "score": score.get(p, 1.0),
                                                "via": "fulltext" if p in score else "explicit"} for p in chosen]})
            previews = []
            for p in chosen:
                r = db.run(check_cypher, {"path": p, "session": session, "mode": mode})
                if r:
                    previews.append({"path": p, "verdict": r[0]["verdict"], "held_by": r[0]["held_by"],
                                     "nearby": r[0]["nearby"], "score": score.get(p)})
            seq, g = self._event(db, session, "flight_plan", now, evidence={"intent": text, "mode": mode, "targets": chosen})
            return {"intent": intent_id, "text": text, "mode": mode, "query": q,
                    "targets": targets, "previews": previews, "seq": seq, "gseq": g}
        out = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "flight_plan", "session": session, **out})
        return out

    def leave_note(self, session: str, path: str, text: str) -> dict:
        def work(db: Db) -> dict:
            now = self._now()
            self._ensure_session(db, session, now)
            self._ensure_file(db, path)
            db.run("""MATCH (s:Session {id: $s}), (f:File {path: $p})
                      CREATE (s)-[:WROTE]->(:Note {text: $t, at: datetime($now), agent: s.agent})-[:ON]->(f)""",
                   {"s": session, "p": path, "t": text[:500], "now": now})
            seq, g = self._event(db, session, "note", now, path=path, evidence={"text": text[:500]})
            return {"path": path, "seq": seq, "gseq": g}
        out = self.dbt.call(lambda db: db.transaction(work))
        self._emit({"type": "note", "session": session, **out})
        return out

    def notes(self, path: str) -> list[dict]:
        return self.dbt.call(lambda db: db.run(
            """MATCH (n:Note)-[:ON]->(:File {path: $p}) RETURN n.agent AS agent, n.text AS text,
               toString(n.at) AS at ORDER BY n.at DESC LIMIT 10""", {"p": path}))

    def metrics(self) -> dict:
        with self._lock:
            lat = sorted(self.latencies)
        def pct(p: float) -> float | None:
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 2) if lat else None
        return {"counts": dict(self.counts), "verdicts": len(lat), "p50_ms": pct(0.5), "p95_ms": pct(0.95)}

    def snapshot(self, max_files: int = 2000) -> dict:
        """Everything the Tower view draws, in one read."""
        def work(db: Db) -> dict:
            files = db.run("""MATCH (f:File) WHERE NOT coalesce(f.deleted, false)
                              RETURN f.path AS path, f.lang AS lang, coalesce(f.unindexed, false) AS unindexed,
                                     COUNT { (f)-[:COUPLED]-() } AS degree
                              ORDER BY degree DESC, path LIMIT $n""", {"n": max_files})
            keep = {f["path"] for f in files}
            edges = [e for e in db.run(
                """MATCH (a:File)-[c:COUPLED]->(b:File)
                   RETURN a.path AS a, b.path AS b, c.why AS why, coalesce(c.co_count, 0) AS co, c.w AS w""")
                if e["a"] in keep and e["b"] in keep]
            sessions = db.run("""MATCH (s:Session)
                                 RETURN s.id AS id, s.agent AS agent, s.kind AS kind, s.slot AS slot,
                                        s.worktree AS worktree, s.branch AS branch, s.intent AS intent,
                                        s.mode AS mode, toString(s.started_at) AS started_at,
                                        toString(s.last_seen) AS last_seen, toString(s.ended_at) AS ended_at,
                                        COUNT { (s)-[:HOLDS]->(:Active) } AS active
                                 ORDER BY s.started_at""")
            claims = db.run("""MATCH (c:Claim)
                               RETURN c.id AS id, c.file AS file, c.session AS session, c.agent AS agent,
                                      c.mode AS mode, c.intent AS intent, 'Active' IN labels(c) AS active,
                                      toString(c.granted_at) AS granted_at, toString(c.expires_at) AS expires_at,
                                      toString(c.released_at) AS released_at, coalesce(c.expired, false) AS expired
                               ORDER BY c.granted_at DESC LIMIT 1000""")
            events = db.run("""MATCH (e:Event)
                               RETURN e.gseq AS gseq, e.session AS session, e.seq AS seq, e.agent AS agent,
                                      e.kind AS kind, e.verdict AS verdict, e.file AS file, e.tool AS tool,
                                      toString(e.at) AS at, e.evidence AS evidence, e.blocked_by AS blocked_by
                               ORDER BY e.gseq DESC LIMIT 1000""")
            for e in events:
                if e["evidence"]:
                    try:
                        e["evidence"] = json.loads(e["evidence"])
                    except ValueError:
                        pass
            meta = db.run("MATCH (m:Meta {key: 'index'}) RETURN m.root_name AS repo, toString(m.indexed_at) AS indexed_at, m.files AS files")
            total = db.run("MATCH (f:File) WHERE NOT coalesce(f.deleted, false) RETURN count(f) AS n")[0]["n"]
            return {"files": files, "edges": edges, "sessions": sessions, "claims": claims,
                    "events": list(reversed(events)), "meta": meta[0] if meta else None,
                    "total_files": total}
        snap = self.dbt.call(work)
        snap["settings"] = self.settings.as_dict()
        snap["metrics"] = self.metrics()
        snap["now"] = self._now()
        return snap


STOPWORDS = set("""the and for with from into that this then than when what will would should could
add adds added make makes change changes changed update updates fix fixes use uses using new old
their there them they its it's are was were has have had not but all any can our out how why
""".split())
