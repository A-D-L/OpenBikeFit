-- Analyses hang from the bike (issue #41): no positions nor revisions any more. Each session
-- (an "analyse" in the interface) keeps its bike, an optional title and the bike's settings.
-- Rebuilt following SQLite's ALTER TABLE procedure: the runner turns foreign keys off around
-- it and checks them before committing, so dropping the old table cascades into nothing.

CREATE TABLE sessions_new (
    id          TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    bike_id     TEXT REFERENCES bikes(id) ON DELETE SET NULL,
    title       TEXT,                         -- NULL: the interface shows its default title
    settings    TEXT NOT NULL DEFAULT '{}',   -- bike settings during this analysis (mm, deg)
    note        TEXT NOT NULL DEFAULT ''
);

INSERT INTO sessions_new (id, created_at, bike_id, title, settings, note)
SELECT s.id, s.created_at, p.bike_id, NULL, COALESCE(r.settings, '{}'),
       CASE WHEN s.note = '' THEN COALESCE(r.note, '') ELSE s.note END
FROM sessions s
LEFT JOIN position_revisions r ON r.id = s.revision_id
LEFT JOIN positions p ON p.id = r.position_id;

DROP TABLE sessions;
ALTER TABLE sessions_new RENAME TO sessions;
CREATE INDEX sessions_by_bike ON sessions(bike_id, created_at);

DROP TABLE position_revisions;
DROP TABLE positions;
