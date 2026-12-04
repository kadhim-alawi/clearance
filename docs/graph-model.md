# Graph model

The graph has two halves joined at the `File` node: a slow-changing map of the code, and a
fast-changing record of who is doing what. Every statement Clearance runs is a `.cypher`
file in [`src/clearance/cypher/`](../src/clearance/cypher).

## Nodes

| Label | Key | Other properties | Written by |
| --- | --- | --- | --- |
| `File` | `path` (repo-relative, unique) | `name`, `lang`, `loc`, `symbols` (search text), `symbol_names`, `deleted`, `unindexed` | Indexer |
| `Folder` | `path` (unique) | `name` | Indexer |
| `Commit` | `sha` (unique) | `subject`, `authored_at`, `files_changed` | Indexer |
| `Author` | `id` (salted hash of the email) | none | Indexer |
| `Session` | `id` (unique) | `agent`, `kind`, `worktree`, `branch`, `intent`, `mode`, `started_at`, `last_seen`, `ended_at`, `seq` | Daemon |
| `Intent` | `id` | `text`, `mode`, `created_at` | Daemon |
| `Claim`, plus `Active` while held | `id` (unique); `file` unique among `Active` | `session`, `agent`, `mode`, `intent`, `granted_at`, `expires_at`, `released_at`, `released_by`, `expired` | Daemon |
| `Event` | (`session`, `seq`) node key | `gseq`, `kind`, `verdict`, `file`, `at`, `agent`, `tool`, `evidence` (JSON), `blocked_by` | Daemon |
| `Note` | none | `text`, `at`, `agent` | Daemon |

`File`, `Commit` and `CO_CHANGED` follow the names of Relate's git-to-graph extension.
`Author` replaces its `Person` label because Clearance keeps no emails.

## Relationships

| Pattern | Properties | Meaning |
| --- | --- | --- |
| `(Folder)-[:CONTAINS]->(Folder or File)` | none | Tree |
| `(File)-[:IMPORTS]->(File)` | `confidence`, `line` | Raw evidence from parsing |
| `(File)-[:CO_CHANGED]->(File)` | `count`, `last_at` | Raw evidence from history; from the smaller path |
| `(File)-[:COUPLED]->(File)` | `why` (list), `w`, `co_count` | Derived; the only edge a verdict walks |
| `(Commit)-[:TOUCHED]->(File)`, `(Author)-[:AUTHORED]->(Commit)` | none | History |
| `(Session)-[:DECLARED]->(Intent)-[:TARGETS]->(File)` | `score`, `via` | Flight plan |
| `(Session)-[:HOLDS]->(Claim)-[:ON]->(File)` | none | Ownership |
| `(Session)-[:EMITTED]->(Event)`, `(Event)-[:NEXT]->(Event)` | none | Per-session timeline |
| `(Event)-[:ABOUT]->(File)`, `(Event)-[:BLOCKED_BY]->(Claim)` | none | What a verdict concerned and what caused it |
| `(Session)-[:WROTE]->(Note)-[:ON]->(File)` | none | Hand-off notes |

## Constraints and indexes

See [`schema.cypher`](../src/clearance/cypher/schema.cypher). The lock is one line:

```cypher
CREATE CONSTRAINT active_file IF NOT EXISTS FOR (a:Active) REQUIRE a.file IS UNIQUE;
```

A claim carries the `Active` label only while held, so the engine itself refuses a second
active claim on one file.

## Deriving the traversal edge

An import always couples two files. History couples them at 5 or more shared commits
(commits touching more than 50 files are ignored). Each `COUPLED` edge records which
evidence it has, so the reason an agent reads can say "imports, 9 shared commits" or
"changed together in 6 commits, no import". See
[`coupled_derive.cypher`](../src/clearance/cypher/coupled_derive.cypher).

## The verdict

[`check.cypher`](../src/clearance/cypher/check.cypher) returns the verdict, the claim that
blocks, and up to five nearby claims with their paths and per-hop evidence, in one
statement:

- **HOLD** if another session holds the file, or holds a file 1 hop away and either side
  is an interface change.
- **ADVISORY** if another session holds a file within 2 hops. The first attempt is denied
  with the reason. A retry within 2 minutes is allowed and logged as `acknowledged`.
- **CLEAR** otherwise. The claim is granted and the agent is told nothing.

The reason text is rendered from those same rows, so the explanation cannot drift from
the decision.

## Transactions

| Operation | Boundary |
| --- | --- |
| Index | Batches of up to 2,000 rows with `UNWIND`, each committed on its own; the code map is rebuildable |
| Check and grant | One transaction: sweep, verdict, grant or refusal, event |
| Release, expiry, notes | One transaction each |
| Export | A read-only open copied into a new `.rl` file |
