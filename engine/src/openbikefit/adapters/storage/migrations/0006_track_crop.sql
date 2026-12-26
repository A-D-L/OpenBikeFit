-- Where the pose model looked for the rider (issue #64). Tracks made before had a detection on
-- every frame.

ALTER TABLE keypoint_tracks ADD COLUMN crop TEXT NOT NULL DEFAULT 'every-frame';
