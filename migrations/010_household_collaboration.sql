ALTER TABLE notes ADD COLUMN storage_owner uuid REFERENCES users(id);
UPDATE notes SET storage_owner = owner;
ALTER TABLE notes ALTER COLUMN storage_owner SET NOT NULL;

-- A transfer changes access, while files, imported originals and Git history
-- remain in the library where the note was first created.
ALTER TABLE journal_imports DROP CONSTRAINT journal_imports_owner_note_id_fkey,
    ADD FOREIGN KEY (note_id) REFERENCES notes(id);
ALTER TABLE vault_asset_links DROP CONSTRAINT vault_asset_links_owner_note_id_fkey,
    ADD FOREIGN KEY (note_id) REFERENCES notes(id);
ALTER TABLE ai_jobs DROP CONSTRAINT ai_jobs_owner_note_id_fkey,
    ADD FOREIGN KEY (note_id) REFERENCES notes(id);
ALTER TABLE ai_suggestions DROP CONSTRAINT ai_suggestions_owner_source_fkey,
    ADD FOREIGN KEY (source) REFERENCES notes(id);
ALTER TABLE note_links DROP CONSTRAINT note_links_owner_source_fkey,
    DROP CONSTRAINT note_links_owner_target_fkey,
    ADD FOREIGN KEY (source) REFERENCES notes(id),
    ADD FOREIGN KEY (target) REFERENCES notes(id);
ALTER TABLE approved_links DROP CONSTRAINT approved_links_owner_source_fkey,
    DROP CONSTRAINT approved_links_owner_target_fkey,
    ADD FOREIGN KEY (source) REFERENCES notes(id),
    ADD FOREIGN KEY (target) REFERENCES notes(id);

CREATE INDEX note_links_by_source ON note_links(source);
CREATE INDEX note_links_by_target ON note_links(target);
CREATE INDEX approved_links_by_source ON approved_links(source);
CREATE INDEX approved_links_by_target ON approved_links(target);

ALTER TABLE note_operations ADD COLUMN editor uuid REFERENCES users(id);
ALTER TABLE note_revisions ADD COLUMN editor uuid REFERENCES users(id);

CREATE TABLE note_editors (
    note_id uuid NOT NULL REFERENCES notes(id),
    member uuid NOT NULL REFERENCES users(id),
    PRIMARY KEY (note_id, member)
);
CREATE INDEX note_editors_member ON note_editors(member);

CREATE TABLE household_requests (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('link', 'transfer')),
    source uuid NOT NULL REFERENCES notes(id),
    target uuid REFERENCES notes(id),
    source_owner uuid NOT NULL REFERENCES users(id),
    recipient uuid NOT NULL REFERENCES users(id),
    requester uuid NOT NULL REFERENCES users(id),
    source_version integer,
    target_version integer,
    suggestion_id uuid UNIQUE REFERENCES ai_suggestions(id),
    reason text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn')),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    CHECK (source_owner <> recipient),
    CHECK (source <> target),
    CHECK ((kind = 'link') = (target IS NOT NULL AND source_version IS NOT NULL AND target_version IS NOT NULL))
);
CREATE UNIQUE INDEX household_open_link ON household_requests (least(source, target), greatest(source, target))
    WHERE kind = 'link' AND status IN ('pending', 'approved');
CREATE UNIQUE INDEX household_open_transfer ON household_requests (source)
    WHERE kind = 'transfer' AND status = 'pending';
CREATE INDEX household_recipient_review ON household_requests (recipient, status, created_at DESC);
CREATE INDEX household_source_review ON household_requests (source_owner, status, created_at DESC);
CREATE INDEX household_requests_source ON household_requests (source);
CREATE INDEX household_requests_target ON household_requests (target);

CREATE OR REPLACE VIEW visible_note_edges AS
    SELECT owner, source, target, 'note'::text AS origin FROM note_links
    UNION ALL
    SELECT a.owner, a.source, a.target, 'reviewed' FROM approved_links a
    WHERE NOT EXISTS (SELECT 1 FROM note_links n WHERE n.source = a.source AND n.target = a.target)
    UNION ALL
    SELECT n.owner, r.source, r.target, 'reviewed' FROM household_requests r JOIN notes n ON n.id = r.source
    WHERE r.kind = 'link' AND r.status = 'approved';
