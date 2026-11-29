from uuid import UUID, uuid4

from flask import Blueprint, abort, g, request

from . import storage
from .storage import db, owner_locks

blueprint = Blueprint("collaboration", __name__, url_prefix="/api")


def can_manage(note):
    return g.user["is_admin"] or note["owner"] == g.user["id"]


def can_edit(connection, note):
    if can_manage(note):
        return True
    return note["status"] != "trash" and connection.execute(
        "SELECT 1 FROM note_editors WHERE note_id = %s AND member = %s", (note["id"], g.user["id"]),
    ).fetchone() is not None


def require_manager(note):
    if not can_manage(note):
        abort(403, "只有笔记所有者和系统管理员可以执行此操作")


def require_editor(connection, note):
    if not can_edit(connection, note):
        abort(403, "这篇笔记仅可阅读，需要所有者授权才能编辑")


def validate_member(connection, note, member):
    if note["status"] == "trash":
        abort(409, "请先恢复这篇笔记")
    if member == note["owner"]:
        abort(400, "请选择其他家庭成员")
    if not connection.execute("SELECT 1 FROM users WHERE id = %s", (member,)).fetchone():
        abort(404, "家庭成员不存在")


def editors(connection, note_id):
    return {"editors": connection.execute(
        """SELECT u.id, u.username FROM note_editors e JOIN users u ON u.id = e.member
           WHERE e.note_id = %s ORDER BY u.username""", (note_id,),
    ).fetchall()}


@blueprint.get("/notes/<uuid:note_id>/editors")
def list_editors(note_id):
    from . import locked_note

    connection = db()
    with locked_note(connection, note_id, shared=True) as note:
        require_manager(note)
        return editors(connection, note_id)


@blueprint.route("/notes/<uuid:note_id>/editors/<uuid:member>", methods=["PUT", "DELETE"])
def update_editor(note_id, member):
    from . import locked_note

    connection = db()
    with locked_note(connection, note_id) as note:
        require_manager(note)
        validate_member(connection, note, member)
        if request.method == "PUT":
            connection.execute("INSERT INTO note_editors VALUES (%s, %s) ON CONFLICT DO NOTHING", (note_id, member))
        else:
            connection.execute("DELETE FROM note_editors WHERE note_id = %s AND member = %s", (note_id, member))
        return editors(connection, note_id)


def link_request(connection, source, target, requester, reason, suggestion=None):
    if source["id"] == target["id"]:
        abort(400, "请选择另一篇笔记")
    if source["owner"] == target["owner"]:
        abort(400, "同一所有者的笔记可直接在正文中插入笔记链接")
    pair = (source["id"], target["id"], target["id"], source["id"])
    if connection.execute(
        """SELECT 1 FROM visible_note_edges
           WHERE (source = %s AND target = %s) OR (source = %s AND target = %s)""", pair,
    ).fetchone():
        return {"status": "approved"}
    created = connection.execute(
        """INSERT INTO household_requests (id, kind, source, target, source_owner, recipient, requester,
                                           source_version, target_version, reason, suggestion_id)
           VALUES (%s, 'link', %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING
           RETURNING id, status""",
        (uuid4(), source["id"], target["id"], source["owner"], target["owner"], requester,
         source["version"], target["version"], reason, suggestion),
    ).fetchone()
    return created or connection.execute(
        """SELECT id, status FROM household_requests WHERE kind = 'link' AND status IN ('pending', 'approved')
           AND ((source = %s AND target = %s) OR (source = %s AND target = %s))""", pair,
    ).fetchone() or {"status": "already_sent"}


@blueprint.post("/notes/<uuid:note_id>/household-requests")
def request_collaboration(note_id):
    from . import locked_note, uuid_value

    connection = db()
    payload = request.get_json()
    with locked_note(connection, note_id) as note, connection.transaction():
        require_manager(note)
        if payload.get("kind") == "transfer":
            if note["kind"] == "daily":
                abort(409, "Journal 可以授权编辑，归属仍绑定原账号和日期")
            member = uuid_value(payload.get("member"))
            validate_member(connection, note, member)
            if connection.execute(
                "SELECT 1 FROM household_requests WHERE source = %s AND kind = 'transfer' AND status = 'pending'",
                (note_id,),
            ).fetchone():
                abort(409, "已有待处理的移交请求")
            item = connection.execute(
                """INSERT INTO household_requests (id, kind, source, source_owner, recipient, requester)
                   VALUES (%s, 'transfer', %s, %s, %s, %s) RETURNING id, status""",
                (uuid4(), note_id, note["owner"], member, g.user["id"]),
            ).fetchone()
        elif payload.get("kind") == "link":
            target_id = uuid_value(payload.get("target"))
            if note["status"] != "active":
                abort(409, "请先恢复这篇笔记")
            target = link_target(connection, target_id)
            if not target:
                abort(404, "目标笔记不存在或已归档")
            reason = payload.get("reason", "")
            if not isinstance(reason, str) or len(reason) > 600 or "\0" in reason:
                abort(400, "双链理由最多 600 字")
            item = link_request(connection, note, target, g.user["id"], reason.strip())
        else:
            abort(400, "请求类型无效")
    return item, 201


def link_target(connection, target_id):
    # Capture the target version before a transfer or edit can update the row.
    return connection.execute(
        """SELECT id, owner, version FROM notes WHERE id = %s AND status = 'active' FOR SHARE""", (target_id,),
    ).fetchone()


@blueprint.get("/household-requests")
def household_requests():
    viewer = g.user["id"]
    direction = request.args.get("direction", "received")
    status = request.args.get("status", "pending")
    if direction not in ("received", "sent") or status not in ("pending", "history"):
        abort(400, "请求筛选条件无效")
    rows = db().execute(
        """SELECT r.id, r.kind, r.status, r.reason, r.source, r.target, r.created_at,
                  s.title AS source_title, t.title AS target_title, a.username AS source_owner,
                  b.username AS recipient, c.username AS requester
           FROM household_requests r JOIN notes s ON s.id = r.source LEFT JOIN notes t ON t.id = r.target
           JOIN users a ON a.id = r.source_owner JOIN users b ON b.id = r.recipient JOIN users c ON c.id = r.requester
           WHERE (CASE WHEN %s = 'received' THEN r.recipient = %s ELSE r.source_owner = %s OR r.requester = %s END)
             AND (r.status = 'pending') = %s
           ORDER BY r.created_at DESC, r.id LIMIT 100""", (direction, viewer, viewer, viewer, status == "pending"),
    ).fetchall()
    return {"requests": rows}


def pending_count(connection, recipient):
    return connection.execute(
        "SELECT count(*) AS count FROM household_requests WHERE recipient = %s AND status = 'pending'", (recipient,),
    ).fetchone()["count"]


@blueprint.post("/household-requests/<uuid:request_id>")
def decide(request_id):
    connection = db()
    action = request.get_json().get("action")
    if action not in ("approve", "reject", "withdraw"):
        abort(400, "请求操作无效")
    item = connection.execute("SELECT * FROM household_requests WHERE id = %s", (request_id,)).fetchone()
    viewer = g.user["id"]
    if not item or (viewer not in (item["recipient"], item["source_owner"], item["requester"]) and not g.user["is_admin"]):
        abort(404, "请求不存在")
    if action == "withdraw":
        if viewer not in (item["source_owner"], item["requester"]) and not g.user["is_admin"]:
            abort(403, "只有发起方可以撤回请求")
    elif viewer != item["recipient"]:
        abort(403, "请由接收人处理此请求")
    status = {"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[action]
    with owner_locks(connection, item["source_owner"], item["recipient"]), connection.transaction():
        item = connection.execute("SELECT * FROM household_requests WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
        if item["status"] == status:
            return {"id": request_id, "status": status}
        if item["status"] != "pending":
            abort(409, "此请求已处理")
        if action == "approve":
            source = connection.execute(
                "SELECT owner, kind, status, version, folder FROM notes WHERE id = %s", (item["source"],),
            ).fetchone()
            if source["owner"] != item["source_owner"] or source["status"] == "trash":
                abort(409, "来源笔记已变化，请重新发起请求")
            if item["kind"] == "transfer":
                transfer(connection, item, source)
            else:
                target = connection.execute("SELECT owner, status, version FROM notes WHERE id = %s", (item["target"],)).fetchone()
                if (source["status"] != "active" or source["version"] != item["source_version"]
                        or target["owner"] != item["recipient"] or target["status"] != "active"
                        or target["version"] != item["target_version"]):
                    abort(409, "笔记内容或归属已变化，请拒绝并请发起人重新提交")
        connection.execute(
            "UPDATE household_requests SET status = %s, decided_at = now() WHERE id = %s", (status, request_id),
        )
    return {"id": request_id, "status": status}


def transfer(connection, item, source):
    previous, recipient, note_id = item["source_owner"], item["recipient"], item["source"]
    # The file and Git history stay put. Pending writes from the prior owner
    # must finish before moving access to the note.
    if connection.execute("SELECT 1 FROM note_operations WHERE note_id = %s", (note_id,)).fetchone():
        abort(409, "笔记仍有待恢复的写入，请稍后再同意")
    connection.execute(
        "UPDATE notes SET owner = %s, accessed_at = NULL, read_position = 0, updated_at = now() WHERE id = %s",
        (recipient, note_id),
    )
    if source["folder"]:
        connection.execute("INSERT INTO note_folders (owner, path) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                           (recipient, source["folder"]))
    connection.execute("DELETE FROM note_editors WHERE note_id = %s AND member = %s", (note_id, recipient))
    connection.execute("UPDATE note_links SET owner = %s WHERE source = %s", (recipient, note_id))
    connection.execute("UPDATE approved_links SET owner = %s WHERE source = %s", (recipient, note_id))
    connection.execute(
        """UPDATE household_requests SET status = 'withdrawn', decided_at = now()
           WHERE status = 'pending' AND kind = 'link' AND (source = %s OR target = %s)""", (note_id, note_id),
    )
    connection.execute(
        """UPDATE ai_jobs SET status = 'stale', finished_at = now()
           WHERE note_id = %s AND owner = %s AND status IN ('queued', 'running')""", (note_id, previous),
    )
    connection.execute(
        """UPDATE ai_suggestions SET status = 'ignored', revision = revision + 1, decided_at = now()
           WHERE source = %s AND owner = %s AND status IN ('pending', 'deferred')""", (note_id, previous),
    )
