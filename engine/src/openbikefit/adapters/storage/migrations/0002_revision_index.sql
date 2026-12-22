-- Faster position history: sessions by revision, revisions by position.

CREATE INDEX sessions_by_revision ON sessions(revision_id);
CREATE INDEX revisions_by_position ON position_revisions(position_id, created_at);
CREATE INDEX positions_by_bike ON positions(bike_id);
