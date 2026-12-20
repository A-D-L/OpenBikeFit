-- Initial schema (ARCHITECTURE.md §9). Times are ISO 8601 in UTC.

CREATE TABLE bikes (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE positions (
    id       TEXT PRIMARY KEY,
    bike_id  TEXT NOT NULL REFERENCES bikes(id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    kind     TEXT NOT NULL
);

CREATE TABLE position_revisions (
    id           TEXT PRIMARY KEY,
    position_id  TEXT NOT NULL REFERENCES positions(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    settings     TEXT NOT NULL DEFAULT '{}',
    note         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE videos (
    id          TEXT PRIMARY KEY,
    sha256      TEXT NOT NULL UNIQUE,
    filename    TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL
);

CREATE TABLE sessions (
    id           TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    revision_id  TEXT REFERENCES position_revisions(id) ON DELETE SET NULL,
    note         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE captures (
    id          TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    view        TEXT NOT NULL,
    camera      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    video_id    TEXT REFERENCES videos(id) ON DELETE SET NULL
);

CREATE TABLE keypoint_tracks (
    id            TEXT PRIMARY KEY,
    capture_id    TEXT NOT NULL REFERENCES captures(id) ON DELETE CASCADE,
    model_id      TEXT NOT NULL,
    model_sha256  TEXT NOT NULL,
    provider      TEXT NOT NULL,
    precision     TEXT NOT NULL,
    params_hash   TEXT NOT NULL,
    frames        INTEGER NOT NULL,
    created_at    TEXT NOT NULL,
    UNIQUE (capture_id, model_sha256, provider, precision, params_hash)
);

CREATE TABLE analyses (
    id                 TEXT PRIMARY KEY,
    track_id           TEXT NOT NULL REFERENCES keypoint_tracks(id) ON DELETE CASCADE,
    profile_id         TEXT NOT NULL,
    algorithm_version  TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    result             TEXT NOT NULL
);

CREATE INDEX captures_by_session ON captures(session_id);
CREATE INDEX tracks_by_capture ON keypoint_tracks(capture_id);
CREATE INDEX analyses_by_track ON analyses(track_id);
