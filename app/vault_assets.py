"""Keep imported materials downloadable without interpreting vault configuration."""
import hashlib
import os
import posixpath
import re
import shutil
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid5

import click
from flask import current_app

WIKI_LINK = re.compile(r"(?<!\\)\[\[([^\]\n]+)\]\]")
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".mp4": "video/mp4",
}
ASSET_LIMIT = 200 * 1024 * 1024


def canonical(value):
    return unicodedata.normalize("NFC", value)


def source_files(root):
    return (
        path for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink() and path.resolve() == path
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
    )


def asset_path(owner, asset_id):
    root = Path(current_app.config["DATA_ROOT"])
    return root / "vault-assets" / str(UUID(str(owner))) / str(UUID(str(asset_id)))


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def asset_entries(root, owner):
    assets = []
    for path in source_files(root):
        if path.suffix.casefold() == ".md":
            continue
        source = canonical(path.relative_to(root).as_posix())
        size = path.stat().st_size
        if size > ASSET_LIMIT:
            raise click.ClickException(f"Imported file exceeds the size limit: {source}")
        assets.append({
            "id": uuid5(owner, "vault-asset-v1:" + source), "source": source, "path": path,
            "size": size, "digest": fingerprint(path),
            "mime": MEDIA_TYPES.get(path.suffix.casefold(), "application/octet-stream"),
        })
    if len({asset["id"] for asset in assets}) != len(assets):
        raise click.ClickException("Duplicate media paths after Unicode normalization")
    return assets


def preflight_assets(connection, owner, assets):
    existing = {row["source_path"]: row for row in connection.execute(
        "SELECT * FROM vault_assets WHERE owner = %s", (owner,),
    ).fetchall()}
    new = []
    for asset in assets:
        prior = existing.get(asset["source"])
        if prior:
            if prior["digest"] != asset["digest"] or prior["id"] != asset["id"]:
                raise click.ClickException(f"Previously imported file changed: {asset['source']}")
        else:
            new.append(asset)
    return new


def copy_asset(connection, owner, asset):
    destination = asset_path(owner, asset["id"])
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            with asset["path"].open("rb") as source:
                shutil.copyfileobj(source, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
            if staged.stat().st_size != asset["size"] or fingerprint(staged) != asset["digest"]:
                raise click.ClickException(f"Source changed during import: {asset['source']}")
            os.replace(staged, destination)
            descriptor = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            staged.unlink(missing_ok=True)
    connection.execute(
        """INSERT INTO vault_assets (id, owner, source_path, digest, size_bytes, mime)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (asset["id"], owner, asset["source"], asset["digest"], asset["size"], asset["mime"]),
    )


def names_index(paths):
    exact = {}
    names = defaultdict(set)
    for path, identifier in paths:
        exact[canonical(path).casefold()] = identifier
        name = PurePosixPath(path).name
        names[canonical(name).casefold()].add(identifier)
        if name.casefold().endswith(".md"):
            names[canonical(name[:-3]).casefold()].add(identifier)
    return exact, names


def local_target(raw, source, index):
    exact, names = index
    destination = canonical(unquote(raw.strip()).replace("\\", "/")).casefold()
    if not destination:
        return None
    relative_dir = PurePosixPath(source).parent.as_posix().casefold()
    for path in (posixpath.normpath(posixpath.join(relative_dir, destination)), destination.lstrip("/")):
        for key in (path, path + ".md"):
            if key in exact:
                return exact[key]
    possibilities = names.get(PurePosixPath(destination).name, set())
    return next(iter(possibilities)) if len(possibilities) == 1 else None


def references(body):
    for match in WIKI_LINK.finditer(body):
        target = match[1].split("|", 1)[0].split("#", 1)[0]
        if target:
            yield target
    for match in re.finditer(r"!?\[[^\]\n]*\]\(<?([^\n)>]+)>?\)", body):
        raw = match[1].strip()
        try:
            parsed = urlsplit(raw)
        except ValueError:
            continue
        if not parsed.scheme and not parsed.netloc and parsed.path:
            yield parsed.path


def record_attachments(connection, owner, notes, assets):
    lookups = names_index((asset["source"], asset["id"]) for asset in assets)
    total = 0
    for note in notes:
        path = note["fields"]["journal_import"]["source_path"]
        found = {local_target(target, path, lookups) for target in references(note["body"])} - {None}
        if found:
            with connection.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO vault_asset_links (owner, note_id, asset_id) VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    ((owner, note["id"], item) for item in found),
                )
        total += len(found)
    return total
