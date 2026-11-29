ALTER TABLE ai_jobs DROP CONSTRAINT ai_jobs_kind_check;
ALTER TABLE ai_jobs ADD CONSTRAINT ai_jobs_kind_check CHECK (kind IN ('analysis', 'question', 'graph', 'revise'));
ALTER TABLE ai_jobs
    ADD COLUMN instruction text NOT NULL DEFAULT '',
    ADD COLUMN research boolean NOT NULL DEFAULT true,
    ADD COLUMN provider text NOT NULL DEFAULT 'codex' CHECK (provider IN ('codex', 'openai')),
    ADD COLUMN provider_version integer NOT NULL DEFAULT 0;
UPDATE ai_jobs SET research = false WHERE kind = 'graph';

ALTER TABLE ai_suggestions DROP CONSTRAINT ai_suggestions_kind_check;
ALTER TABLE ai_suggestions ADD CONSTRAINT ai_suggestions_kind_check CHECK (kind IN ('knowledge', 'correction', 'link', 'reference_check', 'revision'));
ALTER TABLE note_operations ADD COLUMN review_id uuid REFERENCES ai_suggestions(id);

CREATE TABLE ai_provider_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    active text NOT NULL DEFAULT 'codex' CHECK (active IN ('codex', 'openai')),
    model text NOT NULL DEFAULT 'gpt-5-mini',
    base_url text NOT NULL DEFAULT 'https://api.openai.com/v1',
    protocol text NOT NULL DEFAULT 'responses' CHECK (protocol IN ('responses', 'chat')),
    web_search boolean NOT NULL DEFAULT true,
    json_mode boolean NOT NULL DEFAULT true,
    encrypted_key bytea,
    version integer NOT NULL DEFAULT 0
);
INSERT INTO ai_provider_settings DEFAULT VALUES;

ALTER TABLE users ADD COLUMN ai_openai_auto boolean NOT NULL DEFAULT false;
