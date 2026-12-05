"""Print the HOLD from the shipped session, straight from the Relate file.

    python demo/show_hold.py

Opens demo/session.rl read-only with relate-db: no daemon, no server, no account.
"""
from pathlib import Path

import relate

STORE = Path(__file__).with_name("session.rl")
QUERY = """
MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),
      (e)-[:ABOUT]->(f:File)
RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file
"""

db = relate.connect(str(STORE), read_only=True)
cur = db.cursor()
cur.execute(QUERY)
print(f"Opened {STORE.name} with Relate (read-only).")
print(QUERY.strip())
for row in cur.fetchall():
    print(f"\n{row['held']} was held on {row['file']}: {row['blocker']} holds {row['their_file']}.")
db.close()
