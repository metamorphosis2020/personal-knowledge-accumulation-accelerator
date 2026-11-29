CREATE TABLE vault_assets (
    id uuid PRIMARY KEY,
    owner uuid NOT NULL REFERENCES users(id),
    source_path text NOT NULL,
    digest text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    mime text NOT NULL,
    UNIQUE (owner, id),
    UNIQUE (owner, source_path)
);

CREATE TABLE vault_asset_links (
    owner uuid NOT NULL,
    note_id uuid NOT NULL,
    asset_id uuid NOT NULL,
    PRIMARY KEY (owner, note_id, asset_id),
    FOREIGN KEY (owner, note_id) REFERENCES notes(owner, id),
    FOREIGN KEY (owner, asset_id) REFERENCES vault_assets(owner, id)
);
