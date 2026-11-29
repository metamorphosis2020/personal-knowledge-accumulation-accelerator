"""Folder metadata for editable notes and their existing imported paths."""
import unicodedata


def normalize(value):
    if not isinstance(value, str) or any(ord(character) < 32 for character in value):
        raise ValueError("文件夹名称无效")
    value.encode("utf-8")
    value = unicodedata.normalize("NFC", value.strip())
    if not value:
        return ""
    parts = [part.strip() for part in value.split("/")]
    path = "/".join(parts)
    if len(path) > 200 or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("文件夹路径无效，子文件夹可用 / 分隔")
    return path


def create(connection, owner, parent, name):
    if not isinstance(name, str) or "/" in name or not normalize(name):
        raise ValueError("填写单个文件夹名称")
    parent = normalize(parent)
    if parent and parent not in {row["folder"] for row in list_folders(connection, owner)}:
        raise ValueError("上级文件夹不存在")
    path = normalize("/".join(part for part in (parent, name) if part))
    connection.execute(
        "INSERT INTO note_folders (owner, path) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (owner, path),
    )
    return path


def list_folders(connection, owner):
    rows = connection.execute(
        """WITH library AS (
               SELECT folder, count(*) FILTER (WHERE status = 'active') AS active,
                      count(*) FILTER (WHERE status = 'archived') AS archived
               FROM notes WHERE owner = %s AND kind <> 'daily' AND status <> 'trash'
               GROUP BY folder
           ), paths AS (
               SELECT path AS folder FROM note_folders WHERE owner = %s
               UNION SELECT folder FROM library
               UNION SELECT ''::text
           )
           SELECT paths.folder, coalesce(l.active, 0) AS active, coalesce(l.archived, 0) AS archived
           FROM paths LEFT JOIN library l ON l.folder = paths.folder
           ORDER BY paths.folder""", (owner, owner),
    ).fetchall()
    by_path = {row["folder"]: row for row in rows}
    for row in rows:
        parts = row["folder"].split("/")
        for end in range(1, len(parts)):
            parent = "/".join(parts[:end])
            by_path.setdefault(parent, {"folder": parent, "active": 0, "archived": 0})
    return [{**row, "count": row["active"] + row["archived"]} for row in sorted(
        by_path.values(), key=lambda entry: entry["folder"].casefold(),
    )]
