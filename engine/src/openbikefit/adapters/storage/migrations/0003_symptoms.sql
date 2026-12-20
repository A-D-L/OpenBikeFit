-- What the rider feels, one questionnaire per session (docs/BIKEFITTING.md §5).

CREATE TABLE symptom_reports (
    session_id  TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    updated_at  TEXT NOT NULL,
    report      TEXT NOT NULL
);
