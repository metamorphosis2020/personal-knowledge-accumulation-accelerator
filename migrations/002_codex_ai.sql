ALTER TABLE users ADD COLUMN ai_auto boolean NOT NULL DEFAULT true;

CREATE TABLE ai_jobs (
    id uuid PRIMARY KEY,
    owner uuid NOT NULL,
    note_id uuid NOT NULL,
    note_version integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('analysis', 'question')),
    digest text NOT NULL,
    question text NOT NULL DEFAULT '',
    automatic boolean NOT NULL DEFAULT false,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'stale', 'cancelled')),
    error text,
    result jsonb,
    usage jsonb,
    started_at timestamptz,
    finished_at timestamptz,
    available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner, note_id) REFERENCES notes(owner, id),
    UNIQUE (owner, id)
);
CREATE INDEX ai_jobs_ready ON ai_jobs (available_at, created_at) WHERE status = 'queued';
CREATE INDEX ai_jobs_note ON ai_jobs (owner, note_id, created_at DESC);

CREATE TABLE ai_suggestions (
    id uuid PRIMARY KEY,
    owner uuid NOT NULL,
    job_id uuid NOT NULL,
    source uuid NOT NULL,
    source_version integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('knowledge', 'correction', 'link')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'deferred', 'ignored')),
    payload jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    FOREIGN KEY (owner, job_id) REFERENCES ai_jobs(owner, id),
    FOREIGN KEY (owner, source) REFERENCES notes(owner, id)
);
CREATE INDEX ai_suggestions_review ON ai_suggestions (owner, status, created_at DESC);
CREATE INDEX ai_suggestions_note ON ai_suggestions (owner, source);

CREATE TABLE approved_links (
    owner uuid NOT NULL,
    source uuid NOT NULL,
    target uuid NOT NULL,
    suggestion_id uuid NOT NULL UNIQUE REFERENCES ai_suggestions(id),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, source, target),
    FOREIGN KEY (owner, source) REFERENCES notes(owner, id),
    FOREIGN KEY (owner, target) REFERENCES notes(owner, id),
    CHECK (source <> target)
);
CREATE INDEX approved_links_target ON approved_links (owner, target);

CREATE VIEW visible_note_edges AS
    SELECT owner, source, target, 'note'::text AS origin FROM note_links
    UNION ALL
    SELECT a.owner, a.source, a.target, 'reviewed' FROM approved_links a
    WHERE NOT EXISTS (SELECT 1 FROM note_links n
                      WHERE n.owner = a.owner AND n.source = a.source AND n.target = a.target);

CREATE TABLE ai_runtime (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    state text NOT NULL CHECK (state IN ('ready', 'auth', 'unavailable')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
