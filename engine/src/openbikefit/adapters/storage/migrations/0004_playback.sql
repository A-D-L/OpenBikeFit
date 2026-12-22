-- The copy of a capture's video that the interface replays (issue #42): upright, levelled
-- like the keypoints, one frame per source frame. ts holds the source timestamp of each frame
-- (little-endian float64).

CREATE TABLE playbacks (
    capture_id  TEXT PRIMARY KEY REFERENCES captures(id) ON DELETE CASCADE,
    video_id    TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    fps         REAL NOT NULL,
    ts          BLOB NOT NULL
);

CREATE INDEX playbacks_by_video ON playbacks(video_id);
