CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE users (
    id uuid PRIMARY KEY,
    username text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    is_admin boolean NOT NULL DEFAULT false,
    session_version integer NOT NULL DEFAULT 1,
    timezone text NOT NULL,
    theme text NOT NULL DEFAULT 'light' CHECK (theme IN ('light', 'dark')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE login_limits (
    bucket text PRIMARY KEY,
    count integer NOT NULL,
    window_start timestamptz NOT NULL
);

CREATE TABLE notes (
    id uuid PRIMARY KEY,
    owner uuid NOT NULL REFERENCES users(id),
    kind text NOT NULL CHECK (kind IN ('daily', 'article', 'knowledge')),
    journal_date date,
    title text NOT NULL,
    folder text NOT NULL DEFAULT '',
    tags text[] NOT NULL DEFAULT '{}',
    favorite boolean NOT NULL DEFAULT false,
    status text NOT NULL CHECK (status IN ('active', 'archived', 'trash')),
    version integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    accessed_at timestamptz,
    read_position integer NOT NULL DEFAULT 0,
    UNIQUE (owner, id),
    CHECK ((kind = 'daily') = (journal_date IS NOT NULL))
);
CREATE UNIQUE INDEX notes_daily_unique ON notes (owner, journal_date)
    WHERE kind = 'daily' AND status <> 'trash';
CREATE INDEX notes_owner_updated ON notes (owner, status, updated_at DESC);

CREATE TABLE note_index (
    note_id uuid PRIMARY KEY REFERENCES notes(id),
    title text NOT NULL,
    body text NOT NULL
);
CREATE INDEX note_index_title_trgm ON note_index USING gin (title gin_trgm_ops);
CREATE INDEX note_index_body_trgm ON note_index USING gin (body gin_trgm_ops);

CREATE TABLE note_links (
    owner uuid NOT NULL,
    source uuid NOT NULL,
    target uuid NOT NULL,
    PRIMARY KEY (owner, source, target),
    FOREIGN KEY (owner, source) REFERENCES notes(owner, id),
    FOREIGN KEY (owner, target) REFERENCES notes(owner, id),
    CHECK (source <> target)
);
CREATE INDEX note_links_target ON note_links (owner, target);

CREATE TABLE note_revisions (
    note_id uuid NOT NULL REFERENCES notes(id),
    version integer NOT NULL,
    title text NOT NULL,
    reason text NOT NULL,
    git_commit text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (note_id, version)
);

CREATE TABLE note_operations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    note_id uuid NOT NULL,
    owner uuid NOT NULL REFERENCES users(id),
    fields jsonb NOT NULL,
    body text NOT NULL,
    reason text NOT NULL,
    indexed boolean NOT NULL DEFAULT false
);
CREATE INDEX note_operations_owner ON note_operations (owner, id);
