import json
import os
import re
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

import psycopg
from flask import current_app, g
from markdown_it import MarkdownIt
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table").enable("strikethrough")
MAX_BODY_BYTES = 1_000_000
NOTE_URL = re.compile(r"^/notes/([0-9a-fA-F-]{36})$")


class StorageError(Exception):
    pass


def connect():
    return psycopg.connect(os.environ.get("DATABASE_URL", ""), autocommit=True, row_factory=dict_row, connect_timeout=5)


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@contextmanager
def owner_lock(connection, owner, *, shared=False):
    action = "pg_advisory_lock_shared" if shared else "pg_advisory_lock"
    release = "pg_advisory_unlock_shared" if shared else "pg_advisory_unlock"
    key = (f"personal-knowledge:{owner}",)
    connection.execute(f"SELECT {action}(hashtextextended(%s, 0))", key)
    try:
        yield
    finally:
        connection.execute(f"SELECT {release}(hashtextextended(%s, 0))", key)


@contextmanager
def owner_locks(connection, *owners):
    with ExitStack() as locks:
        for owner in sorted(set(owners)):
            locks.enter_context(owner_lock(connection, owner))
        yield


def migrate():
    with connect() as connection, owner_lock(connection, "migrations"):
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        directory = Path(__file__).resolve().parent.parent / "migrations"
        for path in sorted(directory.glob("*.sql")):
            with connection.transaction():
                if not connection.execute("SELECT 1 FROM schema_migrations WHERE name = %s", (path.name,)).fetchone():
                    connection.execute(path.read_text(encoding="utf-8"))
                    connection.execute("INSERT INTO schema_migrations VALUES (%s)", (path.name,))


def git(repo, *arguments, allowed=(0,), raw=False):
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    if result.returncode not in allowed:
        raise StorageError(f"Git {arguments[0]} failed with exit {result.returncode}")
    return (result.stdout if raw else result.stdout.rstrip("\n")), result.returncode


def repo_path(owner):
    return Path(current_app.config["DATA_ROOT"]) / "libraries" / str(UUID(str(owner)))


def import_path(owner, note_id):
    directory = Path(current_app.config["DATA_ROOT"]) / "journal-originals" / str(UUID(str(owner)))
    return directory / f"{UUID(str(note_id))}.md"


def note_path(note_id):
    return f"notes/{UUID(str(note_id))}.md"


def prepare_repo(owner):
    repo = repo_path(owner)
    (repo / "notes").mkdir(parents=True, exist_ok=True, mode=0o700)
    if not (repo / ".git").exists():
        git(repo, "init", "--quiet")
        git(repo, "config", "user.name", "Personal Knowledge")
        git(repo, "config", "user.email", "knowledge@localhost")
        git(repo, "config", "core.autocrlf", "false")
    return repo


def read_note(owner, note_id, commit=None):
    repo = repo_path(owner)
    path = note_path(note_id)
    try:
        if commit:
            content, _ = git(repo, "show", f"{commit}:{path}", raw=True)
        else:
            content = (repo / path).read_text(encoding="utf-8")
        prefix, frontmatter, body = content.split("---\n", 2)
        if prefix:
            raise ValueError("Invalid frontmatter")
        version = int(next(line.split(": ", 1)[1] for line in frontmatter.splitlines() if line.startswith("version: ")))
        return body, version
    except (OSError, StopIteration, ValueError) as error:
        raise StorageError("Markdown document could not be read") from error


def atomic_write(path, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content.encode("utf-8") if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def index_content(connection, owner, note_id, title, body):
    links = set()
    body_text = []
    for token in MARKDOWN.parse(body):
        if token.type in {"fence", "code_block"}:
            body_text.append(token.content)
        inline_text = []
        for child in token.children or ():
            if child.type in {"text", "code_inline", "image"}:
                inline_text.append(child.content)
            if child.type in {"softbreak", "hardbreak"}:
                inline_text.append("\n")
            if child.type == "link_open":
                match = NOTE_URL.fullmatch(child.attrGet("href") or "")
                if match:
                    try:
                        links.add(UUID(match[1]))
                    except ValueError:
                        continue
        if inline_text:
            body_text.append("".join(inline_text))
    connection.execute(
        """INSERT INTO note_index VALUES (%s, %s, %s)
        ON CONFLICT (note_id) DO UPDATE SET title = EXCLUDED.title, body = EXCLUDED.body""",
        (note_id, title, "\n".join(body_text)),
    )
    connection.execute(
        "DELETE FROM note_links WHERE source = %s AND target <> ALL(%s::uuid[])", (note_id, list(links)),
    )
    if links:
        connection.execute(
            """INSERT INTO note_links
               SELECT owner, %s, id FROM notes WHERE owner = %s AND id = ANY(%s) AND id <> %s
               ON CONFLICT DO NOTHING""",
            (note_id, owner, list(links), note_id),
        )


def note_fields(row):
    return {key: row[key] for key in ("kind", "journal_date", "title", "folder", "tags", "favorite", "status", "version", "source_date")}


def enqueue(connection, owner, note_id, fields, body, reason, *, review_id=None, editor=None):
    connection.execute(
        """INSERT INTO note_operations (owner, note_id, fields, body, reason, review_id, editor)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (owner, note_id, Jsonb(fields), body, reason, review_id, editor),
    )
    return drain(connection, owner)


def drain(connection, owner):
    operations = connection.execute(
        """SELECT o.*, n.owner AS current_owner, coalesce(n.storage_owner, o.owner) AS storage_owner
           FROM note_operations o LEFT JOIN notes n ON n.id = o.note_id
           WHERE o.owner = %s ORDER BY o.id""", (owner,),
    ).fetchall()
    for operation in operations:
        if operation["current_owner"] not in (None, owner):
            raise StorageError("Operation no longer belongs to the note owner")
        with owner_lock(connection, f"repo:{operation['storage_owner']}"):
            if not drain_operation(connection, owner, operation):
                return False
    return True


def drain_operation(connection, owner, operation):
    fields = operation["fields"]
    note_id = operation["note_id"]
    body = operation["body"]
    reason = operation["reason"]
    path = note_path(note_id)
    if not operation["indexed"]:
        try:
            repo = prepare_repo(operation["storage_owner"])
            header = {"id": str(note_id), **fields}
            frontmatter = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in header.items())
            atomic_write(repo / path, f"---\n{frontmatter}\n---\n{body}")
        except (OSError, subprocess.TimeoutExpired) as error:
            raise StorageError("Markdown write is pending") from error
        with connection.transaction():
            connection.execute(
                """INSERT INTO notes (id, owner, storage_owner, kind, journal_date, title, folder, tags, favorite, status, version, source_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, folder = EXCLUDED.folder,
                    tags = EXCLUDED.tags, favorite = EXCLUDED.favorite, status = EXCLUDED.status,
                    version = EXCLUDED.version, updated_at = now()""",
                (note_id, owner, operation["storage_owner"], fields["kind"], fields["journal_date"], fields["title"], fields["folder"],
                 fields["tags"], fields["favorite"], fields["status"], fields["version"], fields.get("source_date")),
            )
            if fields["kind"] != "daily" and fields["folder"]:
                connection.execute(
                    "INSERT INTO note_folders (owner, path) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (owner, fields["folder"]),
                )
            index_content(connection, owner, note_id, fields["title"], body)
            connection.execute(
                "INSERT INTO note_revisions (note_id, version, title, reason, editor) VALUES (%s, %s, %s, %s, %s)",
                (note_id, fields["version"], fields["title"], reason, operation["editor"]),
            )
            if reason == "Import journal":
                imported = fields["journal_import"]
                connection.execute(
                    """INSERT INTO journal_imports (owner, note_id, source_path, digest)
                       VALUES (%s, %s, %s, %s)""",
                    (owner, note_id, imported["source_path"], imported["digest"]),
                )
            review_id = operation["review_id"] or (note_id if reason == "AI review" else None)
            if review_id:
                approved = connection.execute(
                    """UPDATE ai_suggestions SET status = 'approved', revision = revision + 1, decided_at = now()
                       WHERE id = %s AND owner = %s AND status = 'pending'
                       RETURNING job_id, source, source_version, kind""", (review_id, owner),
                ).fetchone()
                if approved and approved["kind"] in {"folder", "revision"}:
                    # A folder move preserves contents. An approved rewrite keeps
                    # the organization suggestions from that same analysis usable.
                    compatible = ["folder", "link"]
                    if approved["kind"] == "folder":
                        compatible += ["revision", "knowledge", "correction"]
                    connection.execute(
                        """UPDATE ai_suggestions SET source_version = %s
                           WHERE owner = %s AND job_id = %s AND source = %s AND source_version = %s
                             AND status IN ('pending', 'deferred') AND kind = ANY(%s)""",
                        (fields["version"], owner, approved["job_id"], approved["source"],
                         approved["source_version"], compatible),
                    )
                    if approved["kind"] == "folder":
                        connection.execute(
                            """UPDATE household_requests r SET source_version = %s
                               FROM ai_suggestions s WHERE s.id = r.suggestion_id AND s.job_id = %s
                                 AND r.status = 'pending' AND r.source = %s AND r.source_version = %s""",
                            (fields["version"], approved["job_id"], approved["source"], approved["source_version"]),
                        )
            connection.execute("UPDATE note_operations SET indexed = true WHERE id = %s", (operation["id"],))
    try:
        repo = prepare_repo(operation["storage_owner"])
        git(repo, "add", "--", path)
        _, changed = git(repo, "diff", "--cached", "--quiet", "--", path, allowed=(0, 1))
        if changed:
            git(repo, "commit", "--quiet", "-m", f"{reason} {note_id} v{fields['version']}", "--", path)
        commit, _ = git(repo, "log", "-1", "--format=%H", "--", path)
        if not commit:
            raise StorageError("Git revision unavailable")
    except (StorageError, OSError, subprocess.TimeoutExpired):
        current_app.logger.warning("Git revision pending for note %s v%s", note_id, fields["version"])
        return False
    with connection.transaction():
        connection.execute(
            "UPDATE note_revisions SET git_commit = %s WHERE note_id = %s AND version = %s",
            (commit, note_id, fields["version"]),
        )
        connection.execute("DELETE FROM note_operations WHERE id = %s", (operation["id"],))
    return True
