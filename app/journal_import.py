"""Copy a daily-notes folder or complete vault into the knowledge volume."""
import hashlib
import json
import re
import unicodedata
from datetime import date
from pathlib import Path
from uuid import uuid5

from psycopg.types.json import Jsonb

import click

from . import ai, ai_provider, storage, vault_assets, vault_graph

DATED = re.compile(r"(\d{4})[.\-_](\d{1,2})[.\-_](\d{1,2})")
TAG = re.compile(r"^\s+-\s*(.+?)\s*$")
IMPORT_LIMIT = 1_000_000


def iso(value):
    match = DATED.fullmatch(value)
    if not match:
        return None
    return date(*(int(part) for part in match.groups())).isoformat()


def metadata(text):
    if not text.startswith("---\n"):
        return [], None, text
    head, separator, body = text[4:].partition("\n---\n")
    if not separator:
        return [], None, text
    tags = []
    source_date = None
    in_tags = False
    for line in head.splitlines():
        if line == "tags:":
            in_tags = True
            continue
        tag = TAG.fullmatch(line) if in_tags else None
        if tag:
            value = tag[1].strip('"\'').strip()
            if value and len(value) <= 40:
                tags.append(value)
            continue
        in_tags = False
        if line.startswith("date:"):
            source_date = iso(line.split(":", 1)[1].strip().strip('"\''))
    return list(dict.fromkeys(tags))[:30], source_date, body


def entry_fields(kind, title, folder, tags, source_date=None):
    return {
        "kind": kind, "journal_date": source_date if kind == "daily" else None, "source_date": source_date,
        "title": title, "folder": folder, "tags": tags, "favorite": False, "status": "active", "version": 1,
    }


def journal_entries(root, owner, explicit_folder, whole_vault=False):
    root = root.resolve(strict=True)
    config = {}
    config_path = root / ".obsidian" / "daily-notes.json"
    if not explicit_folder and config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8"))
    folder = explicit_folder or config.get("folder")
    journal = None
    if isinstance(folder, str) and folder.strip():
        journal = (root / folder).resolve(strict=True)
        if not journal.is_relative_to(root) or not journal.is_dir():
            raise click.ClickException("The daily notes folder must be inside the source folder")
    elif not whole_vault:
        raise click.ClickException("The daily notes folder must be specified")
    template = Path(config.get("template") or "Template").stem.casefold()
    entries = []
    skipped = {"template": 0, "empty": 0}
    for path in vault_assets.source_files(root if whole_vault else journal):
        relative = path.relative_to(root)
        if path.suffix.casefold() != ".md":
            continue
        is_template = path.stem.casefold() in {"template", template}
        if is_template and not whole_vault:
            skipped["template"] += 1
            continue
        raw = path.read_bytes()
        if len(raw) > IMPORT_LIMIT or b"\0" in raw:
            raise click.ClickException(f"Unreadable Markdown file {relative}")
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        tags, recorded_date, body = metadata(text)
        if not body.strip() and not whole_vault:
            skipped["empty"] += 1
            continue
        in_journal = journal is not None and path.is_relative_to(journal) and not is_template and bool(body.strip())
        journal_date = iso(path.stem) if in_journal else None
        kind = "daily" if journal_date else "article" if in_journal else "knowledge"
        source = unicodedata.normalize("NFC", relative.as_posix())
        stable = uuid5(owner, "journal-import-v1:" + source)
        fields = entry_fields(
            kind, path.stem, relative.parent.as_posix() if len(relative.parts) > 1 else "", tags,
            journal_date or recorded_date,
        )
        checksum = hashlib.sha256(raw).hexdigest()
        fields["journal_import"] = {"source_path": source, "digest": checksum}
        entries.append({"id": stable, "fields": fields, "body": body, "raw": raw})
    if not entries:
        raise click.ClickException("No matching Markdown files found")
    if len({item["id"] for item in entries}) != len(entries):
        raise click.ClickException("Duplicate journal paths after Unicode normalization")
    return entries, skipped


def reference_entries(path, owner):
    records = json.loads(path.read_text(encoding="utf-8")) if path else []
    results = []
    for record in records:
        title = record["title"].strip()
        slug = record["slug"]
        if not title or len(title) > 200 or not re.fullmatch(r"[a-z0-9-]+", slug):
            raise click.ClickException("Invalid public reference title or ID")
        body = record["body"].strip() + "\n"
        if len(body.encode()) > IMPORT_LIMIT or "\0" in body:
            raise click.ClickException("Invalid public reference body")
        stable = uuid5(owner, "public-reference-v1:" + slug)
        fields = entry_fields("knowledge", title, "公开资料补充", record["tags"])
        results.append({"id": stable, "fields": fields, "body": body})
    if len({item["id"] for item in results}) != len(results):
        raise click.ClickException("Duplicate public reference ID")
    return results


def preflight(connection, owner, journals, references):
    existing = connection.execute(
        "SELECT id, kind, title, journal_date::text, status FROM notes WHERE owner = %s OR storage_owner = %s",
        (owner, owner),
    ).fetchall()
    notes = {note["id"]: note for note in existing}
    dates = {note["journal_date"]: note["id"] for note in existing
             if note["kind"] == "daily" and note["status"] != "trash"}
    sources = {row["source_path"]: row for row in connection.execute(
        "SELECT note_id, source_path, digest FROM journal_imports WHERE owner = %s", (owner,),
    ).fetchall()}
    journal_new = []
    for entry in journals:
        proposed = entry["fields"]
        snapshot = proposed["journal_import"]
        prior = sources.get(snapshot["source_path"])
        if prior:
            if prior["digest"] != snapshot["digest"] or prior["note_id"] != entry["id"]:
                raise click.ClickException(f"Previously imported source changed: {snapshot['source_path']}")
            continue
        day = proposed["journal_date"]
        if entry["id"] in notes or day and day in dates:
            raise click.ClickException(f"An existing note or duplicate date requires a decision: {proposed['title']}")
        if day:
            dates[day] = entry["id"]
        journal_new.append(entry)
    reference_new = []
    by_title = {note["title"].casefold() for note in existing if note["status"] != "trash"}
    for entry in references:
        title = entry["fields"]["title"].casefold()
        if entry["id"] in notes:
            continue
        if title in by_title:
            raise click.ClickException(f"An existing knowledge title requires a decision: {entry['fields']['title']}")
        by_title.add(title)
        reference_new.append(entry)
    return journal_new, reference_new


def add_reference_checks(connection, owner, job_id, journals, path):
    checks = json.loads(path.read_text(encoding="utf-8"))
    added = 0
    with connection.transaction():
        for issue in checks:
            quote = issue["quote"].strip()
            title = issue["title"].strip()
            reason = issue["reason"].strip()
            if not quote or not title or not reason or max(map(len, (quote, title, reason))) > 800:
                raise click.ClickException("Invalid reference check")
            for entry in journals:
                note = connection.execute(
                    "SELECT version, status, storage_owner FROM notes WHERE id = %s AND owner = %s",
                    (entry["id"], owner),
                ).fetchone()
                if not note or note["status"] != "active":
                    continue
                body, version = storage.read_note(note["storage_owner"], entry["id"])
                if version != note["version"] or quote not in body:
                    continue
                issue_id = uuid5(job_id, f"reference:{entry['id']}:{quote}")
                payload = {"title": title, "original": quote, "reason": reason,
                           "references": issue.get("references", [])}
                added += connection.execute(
                    """INSERT INTO ai_suggestions (id, owner, job_id, source, source_version, kind, payload)
                       VALUES (%s, %s, %s, %s, %s, 'reference_check', %s) ON CONFLICT (id) DO NOTHING""",
                    (issue_id, owner, job_id, entry["id"], version, Jsonb(payload)),
                ).rowcount
    return added


@click.command("import-journal")
@click.argument("source", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--owner", required=True)
@click.option("--folder", help="Daily notes directory relative to the source folder.")
@click.option("--whole-vault", is_flag=True, help="Include every visible Markdown file and accompanying material.")
@click.option("--references", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--checks", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--apply", is_flag=True, help="Write notes and their original files.")
@click.option("--reanalyze", is_flag=True, help="Queue one Codex graph job for the selected notes.")
def import_journal(source, owner, folder, whole_vault, references, checks, apply, reanalyze):
    if checks and not reanalyze:
        raise click.ClickException("Reference checks require a graph job")
    with storage.connect() as connection:
        account = connection.execute("SELECT id FROM users WHERE username = %s", (owner.lower(),)).fetchone()
        if not account:
            raise click.ClickException("The destination account does not exist")
        user = account["id"]
        try:
            journals, skipped = journal_entries(source, user, folder, whole_vault)
            public = reference_entries(references, user)
            assets = vault_assets.asset_entries(source.resolve(), user) if whole_vault else []
        except (OSError, UnicodeError, ValueError, KeyError) as error:
            raise click.ClickException(f"Cannot read import inputs: {error}") from error
        if apply and reanalyze and not ai_provider.ready(ai_provider.settings(connection)):
            raise click.ClickException("An AI provider must be configured to queue graph analysis")
        with storage.owner_lock(connection, user):
            if apply and not storage.drain(connection, user):
                raise click.ClickException("The library has pending Git writes")
            new_journals, new_public = preflight(connection, user, journals, public)
            new_assets = vault_assets.preflight_assets(connection, user, assets)
            click.echo(json.dumps({
                "daily": sum(item["fields"]["kind"] == "daily" for item in journals),
                "articles": sum(item["fields"]["kind"] == "article" for item in journals),
                "markdown_files": len(journals), "new_markdown": len(new_journals),
                "new_public_references": len(new_public), "skipped": skipped,
                "materials": len(assets), "new_materials": len(new_assets),
            }))
            if not apply:
                return
            for entry in new_journals:
                original = storage.import_path(user, entry["id"])
                original.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                storage.atomic_write(original, entry["raw"])
                if not storage.enqueue(connection, user, entry["id"], entry["fields"], entry["body"], "Import journal"):
                    raise click.ClickException("A journal was saved and its Git revision is pending. Retry after recovery.")
            for entry in new_public:
                if not storage.enqueue(connection, user, entry["id"], entry["fields"], entry["body"], "Add public reference"):
                    raise click.ClickException("A reference was saved and its Git revision is pending. Retry after recovery.")
            if whole_vault:
                for asset in new_assets:
                    vault_assets.copy_asset(connection, user, asset)
                count = vault_assets.record_attachments(connection, user, journals, assets)
                click.echo(json.dumps({"material_links": count}))
            if reanalyze:
                if whole_vault:
                    jobs, old_links = vault_graph.schedule_vault(connection, user, journals, public)
                else:
                    owned = [row["id"] for row in connection.execute(
                        "SELECT id FROM notes WHERE owner = %s AND status = 'active' AND id = ANY(%s)",
                        (user, [entry["id"] for entry in journals + public]),
                    )]
                    jobs = [ai.schedule_graph(connection, user, owned)] if len(owned) >= 2 else []
                    old_links = None
                added = add_reference_checks(connection, user, jobs[0], journals, checks) if jobs and checks else 0
                link_checks, missing_targets = vault_graph.queue_link_checks(connection, user, jobs[0]) if jobs and whole_vault else (0, 0)
                click.echo(json.dumps({"graph_jobs": [str(job) for job in jobs], "reference_checks": added,
                                       "old_links": old_links, "link_checks": link_checks, "missing_targets": missing_targets}))


@click.command("check-vault-links")
@click.option("--owner", required=True)
def check_vault_links(owner):
    with storage.connect() as connection:
        account = connection.execute("SELECT id FROM users WHERE username = %s", (owner.lower(),)).fetchone()
        if not account:
            raise click.ClickException("The destination account does not exist")
        user = account["id"]
        with storage.owner_lock(connection, user):
            job = connection.execute(
                """SELECT id FROM ai_jobs WHERE owner = %s AND kind = 'graph' AND graph_input ? 'focus'
                   ORDER BY created_at DESC LIMIT 1""", (user,),
            ).fetchone()
            if not job:
                raise click.ClickException("No whole-vault graph job found")
            checks, count = vault_graph.queue_link_checks(connection, user, job["id"])
    click.echo(json.dumps({"link_checks": checks, "missing_targets": count}))
