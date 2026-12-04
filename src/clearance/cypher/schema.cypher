// Clearance schema. Every statement is idempotent.
CREATE CONSTRAINT file_path   IF NOT EXISTS FOR (f:File)    REQUIRE f.path IS UNIQUE;
CREATE CONSTRAINT folder_path IF NOT EXISTS FOR (d:Folder)  REQUIRE d.path IS UNIQUE;
CREATE CONSTRAINT commit_sha  IF NOT EXISTS FOR (c:Commit)  REQUIRE c.sha IS UNIQUE;
CREATE CONSTRAINT author_id   IF NOT EXISTS FOR (a:Author)  REQUIRE a.id IS UNIQUE;
CREATE CONSTRAINT session_id  IF NOT EXISTS FOR (s:Session) REQUIRE s.id IS UNIQUE;
CREATE CONSTRAINT claim_id    IF NOT EXISTS FOR (c:Claim)   REQUIRE c.id IS UNIQUE;
// The lock: a claim carries the Active label only while held, so the engine
// itself refuses a second active claim on one file.
CREATE CONSTRAINT active_file IF NOT EXISTS FOR (a:Active)  REQUIRE a.file IS UNIQUE;
CREATE CONSTRAINT event_key   IF NOT EXISTS FOR (e:Event)   REQUIRE (e.session, e.seq) IS NODE KEY;
CREATE INDEX claim_expiry     IF NOT EXISTS FOR (c:Claim)   ON (c.expires_at);
CREATE INDEX event_gseq       IF NOT EXISTS FOR (e:Event)   ON (e.gseq);
CREATE FULLTEXT INDEX file_text      IF NOT EXISTS FOR (f:File)   ON EACH [f.path, f.symbols];
CREATE FULLTEXT INDEX commit_subject IF NOT EXISTS FOR (c:Commit) ON EACH [c.subject];
