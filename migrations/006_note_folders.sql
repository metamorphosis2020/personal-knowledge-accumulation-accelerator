CREATE TABLE note_folders (
    owner uuid NOT NULL REFERENCES users(id),
    path text NOT NULL CHECK (char_length(path) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, path)
);

INSERT INTO note_folders (owner, path)
    SELECT DISTINCT owner, folder FROM notes WHERE kind <> 'daily' AND folder <> ''
    ON CONFLICT DO NOTHING;
