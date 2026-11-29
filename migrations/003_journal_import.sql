ALTER TABLE notes ADD COLUMN source_date date;

CREATE TABLE journal_imports (
    owner uuid NOT NULL,
    note_id uuid NOT NULL,
    source_path text NOT NULL,
    digest text NOT NULL,
    PRIMARY KEY (owner, note_id),
    UNIQUE (owner, source_path),
    FOREIGN KEY (owner, note_id) REFERENCES notes(owner, id)
);

ALTER TABLE ai_jobs DROP CONSTRAINT ai_jobs_kind_check;
ALTER TABLE ai_jobs ADD CONSTRAINT ai_jobs_kind_check CHECK (kind IN ('analysis', 'question', 'graph'));
ALTER TABLE ai_jobs ADD COLUMN graph_input jsonb;
