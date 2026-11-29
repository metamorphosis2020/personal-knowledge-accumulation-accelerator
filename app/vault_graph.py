"""Group source notes for Codex while giving every batch the full title catalogue."""
from . import ai
from .vault_assets import local_target, names_index, references


def graph_hints(notes):
    index = names_index(
        (note["fields"]["journal_import"]["source_path"], note["id"]) for note in notes
    )
    hints = {}
    for note in notes:
        source = note["fields"]["journal_import"]["source_path"]
        targets = {local_target(target, source, index) for target in references(note["body"])}
        targets -= {None, note["id"]}
        hints[note["id"]] = sorted(targets, key=str)
    return hints


def focus_groups(notes, hints):
    batch = []
    weight = 0
    size = 0
    for note in notes:
        item_weight = max(1, len(hints.get(note["id"], ())))
        item_size = len(note["body"].encode("utf-8"))
        if batch and (len(batch) >= 18 or weight + item_weight > 34 or size + item_size > 51_000):
            yield batch
            batch = []
            weight = 0
            size = 0
        batch.append(note["id"])
        weight += item_weight
        size += item_size
    if batch:
        yield batch


def schedule_vault(connection, owner, notes, public):
    local = {row["id"] for row in connection.execute(
        "SELECT id FROM notes WHERE owner = %s AND status = 'active'", (owner,),
    )}
    notes = [note for note in notes if note["id"] in local]
    public = [note for note in public if note["id"] in local]
    material = notes + public
    if len(material) < 2:
        return [], 0
    identifiers = [note["id"] for note in material]
    hints = graph_hints(notes)
    return [
        ai.schedule_graph(connection, owner, identifiers, focus=batch, hints=hints)
        for batch in focus_groups(material, hints)
    ], sum(map(len, hints.values()))


def queue_link_checks(connection, owner, job_id):
    """Record missing legacy targets once per note, leaving the source intact."""
    from uuid import uuid5

    from psycopg.types.json import Jsonb

    from . import storage

    notes = connection.execute(
        """SELECT j.note_id, j.source_path, n.version, n.status, n.owner FROM journal_imports j
           JOIN notes n ON n.id = j.note_id WHERE j.owner = %s""", (owner,),
    ).fetchall()
    assets = connection.execute("SELECT id, source_path FROM vault_assets WHERE owner = %s", (owner,)).fetchall()
    index = names_index([(note["source_path"], note["note_id"]) for note in notes]
                        + [(asset["source_path"], asset["id"]) for asset in assets])
    issues = 0
    missing_total = 0
    with connection.transaction():
        for note in notes:
            if note["status"] != "active" or note["owner"] != owner:
                continue
            body, version = storage.read_note(owner, note["note_id"])
            if version != note["version"]:
                continue
            missing = sorted({target.strip() for target in references(body)
                              if not local_target(target, note["source_path"], index)}, key=str.casefold)
            if not missing:
                continue
            issue_id = uuid5(owner, "vault-missing-links-v1:" + str(note["note_id"]) + ":" +
                             ai.digest("\n".join(missing)))
            payload = {
                "title": f"旧链接待核对（{len(missing)} 条）",
                "reason": "上传库里找不到唯一对应文件。这里保留旧链接的写法，方便核对目标或补回缺少的文件。",
                "legacy_targets": missing,
            }
            issues += connection.execute(
                """INSERT INTO ai_suggestions (id, owner, job_id, source, source_version, kind, payload)
                   VALUES (%s, %s, %s, %s, %s, 'reference_check', %s) ON CONFLICT (id) DO NOTHING""",
                (issue_id, owner, job_id, note["note_id"], version, Jsonb(payload)),
            ).rowcount
            missing_total += len(missing)
    return issues, missing_total
