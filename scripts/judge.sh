#!/bin/sh
# Clone-to-first-verdict, as a judge would do it, in a throwaway virtual environment.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python3 -m venv "$tmp/venv"
. "$tmp/venv/bin/activate"
start=$(date +%s)
pip install -q "$here"
clearance --version
clearance doctor || true
clearance demo --headless --dir "$tmp/demo"
python - "$here/demo/session.rl" <<'PY'
import sys, relate
cur = relate.connect(sys.argv[1], read_only=True).cursor()
cur.execute("MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim), (e)-[:ABOUT]->(f:File) RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file")
rows = [dict(r) for r in cur.fetchall()]
assert rows == [{'held': 'agent-2', 'file': 'api/session.py', 'blocker': 'agent-1', 'their_file': 'auth/token.py'}], rows
print("shipped store OK:", rows[0])
PY
echo "judge path passed in $(( $(date +%s) - start ))s"
