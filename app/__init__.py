import os
import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import click
import psycopg
from flask import Flask, abort, g, jsonify, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import ai, collaboration, journal_import, note_folders, note_images, storage, vault_assets
from .storage import db, owner_lock

NOTE_SELECT = """notes.id, notes.owner, notes.kind, notes.journal_date::text, notes.title, notes.folder,
                 notes.tags, notes.favorite, notes.status, notes.version, notes.created_at, notes.updated_at,
                 notes.accessed_at, notes.read_position, notes.source_date::text"""
USERNAME = re.compile(r"[a-zA-Z0-9_.-]{2,48}")


def create_app():
    app = Flask(__name__)
    app.register_blueprint(ai.blueprint)
    app.register_blueprint(collaboration.blueprint)
    app.cli.add_command(journal_import.import_journal)
    app.cli.add_command(journal_import.check_vault_links)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        DATA_ROOT=os.environ.get("DATA_ROOT", "/data"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError("Set SECRET_KEY to at least 32 characters")
    dummy_hash = generate_password_hash(token_urlsafe(24))

    @app.teardown_appcontext
    def close_connection(_error):
        connection = g.pop("db", None)
        if connection:
            connection.close()

    @app.before_request
    def authorize():
        g.user = None
        if request.endpoint in {"static", "health"}:
            return
        user_id = session.get("user")
        if user_id:
            g.user = db().execute(
                "SELECT id, username, is_admin, session_version, timezone, theme, ai_auto, ai_openai_auto FROM users WHERE id = %s",
                (user_id,),
            ).fetchone()
            if not g.user or g.user["session_version"] != session.get("session_version"):
                session.clear()
                g.user = None
        if request.path.startswith("/api/") and request.endpoint not in {"login", "session_info"} and not g.user:
            abort(401, "请重新登录")
        if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            expected = session.get("csrf", "")
            if not expected or not compare_digest(expected, request.headers.get("X-CSRF-Token", "")):
                abort(403, "会话校验失败，请刷新页面")
            if request.endpoint != "upload_note_image" and not isinstance(request.get_json(silent=True), dict):
                abort(400, "请求内容必须是 JSON 对象")

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.errorhandler(storage.StorageError)
    @app.errorhandler(psycopg.Error)
    def persistence_error(error):
        app.logger.error("Persistence error %s at %s", type(error).__name__, request.endpoint)
        return jsonify(error="存储暂不可用，请保留修改并重试"), 503

    @app.get("/health")
    def health():
        db().execute("SELECT 1 FROM schema_migrations LIMIT 1")
        return {"status": "ok"}

    @app.get("/")
    @app.get("/<any(journal,knowledge,graph,family,materials,review,study,settings,trash):page>")
    @app.get("/notes/<uuid:note_id>")
    def shell(page=None, note_id=None):
        return render_template("index.html")

    @app.get("/api/session")
    def session_info():
        if "csrf" not in session:
            session["csrf"] = token_urlsafe(32)
        return {"user": g.user, "csrf": session["csrf"]}

    @app.post("/api/login")
    def login():
        payload = request.get_json()
        username = str(payload.get("username", "")).strip().lower()[:48]
        password = payload.get("password", "")
        if not isinstance(password, str) or len(password) > 512:
            abort(400, "密码格式无效")
        bucket = f"{request.remote_addr}:{username}"
        connection = db()
        with connection.transaction():
            connection.execute("DELETE FROM login_limits WHERE window_start < now() - interval '1 day'")
            attempt = connection.execute(
                """INSERT INTO login_limits VALUES (%s, 1, now())
                   ON CONFLICT (bucket) DO UPDATE SET
                       count = CASE WHEN login_limits.window_start < now() - interval '15 minutes'
                                    THEN 1 ELSE login_limits.count + 1 END,
                       window_start = CASE WHEN login_limits.window_start < now() - interval '15 minutes'
                                           THEN now() ELSE login_limits.window_start END
                   RETURNING count""", (bucket,)
            ).fetchone()
        if attempt["count"] > 10:
            abort(429, "登录尝试次数过多，请稍后再试")
        user = connection.execute("SELECT * FROM users WHERE username = %s", (username,)).fetchone()
        if not check_password_hash(user["password_hash"] if user else dummy_hash, password) or not user:
            abort(401, "用户名或密码错误")
        connection.execute("DELETE FROM login_limits WHERE bucket = %s", (bucket,))
        start_session(user)
        return session_info()

    @app.post("/api/logout")
    def logout():
        session.clear()
        return {}, 200

    @app.get("/api/members")
    def members():
        return {"members": db().execute("SELECT id, username FROM users ORDER BY username").fetchall()}

    @app.post("/api/members")
    def create_member():
        if not g.user["is_admin"]:
            abort(403, "仅管理员可创建账号")
        data = request.get_json()
        try:
            create_account(db(), data.get("username", ""), data.get("password", ""), g.user["timezone"])
        except (ValueError, psycopg.errors.UniqueViolation) as error:
            message = str(error) if isinstance(error, ValueError) else "该用户名已存在"
            abort(400, message)
        return members(), 201

    @app.post("/api/members/<uuid:member_id>/password")
    def reset_member_password(member_id):
        if not g.user["is_admin"]:
            abort(403, "仅管理员可重置成员密码")
        try:
            digest = password_hash(request.get_json().get("password"))
        except ValueError as error:
            abort(400, str(error))
        updated = db().execute(
            """UPDATE users SET password_hash = %s, session_version = session_version + 1
               WHERE id = %s RETURNING id, session_version""", (digest, member_id),
        ).fetchone()
        if not updated:
            abort(404, "家庭成员不存在")
        if member_id == g.user["id"]:
            start_session(updated)
            return session_info()
        return {}

    @app.patch("/api/settings")
    def settings():
        payload = request.get_json()
        zone = payload.get("timezone", g.user["timezone"])
        theme = payload.get("theme", g.user["theme"])
        automatic = payload.get("ai_auto")
        openai_automatic = payload.get("ai_openai_auto")
        if any(key in payload and type(payload[key]) is not bool for key in ("ai_auto", "ai_openai_auto")):
            abort(400, "自动分析设置无效")
        if theme not in ("light", "dark") or not isinstance(zone, str) or len(zone) > 80:
            abort(400, "设置值无效")
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            abort(400, "时区无效，请使用 UTC 或有效的 IANA 时区名称")
        connection = db()
        owner = g.user["id"]
        with owner_lock(connection, owner), connection.transaction():
            g.user = connection.execute(
                """UPDATE users SET timezone = %s, theme = %s, ai_auto = coalesce(%s, ai_auto),
                                    ai_openai_auto = coalesce(%s, ai_openai_auto) WHERE id = %s
                   RETURNING id, username, is_admin, session_version, timezone, theme, ai_auto, ai_openai_auto""",
                (zone, theme, automatic, openai_automatic, owner),
            ).fetchone()
            disabled = [provider for provider, enabled in (("codex", automatic), ("openai", openai_automatic))
                        if enabled is False]
            if disabled:
                connection.execute(
                    """UPDATE ai_jobs SET status = 'cancelled', finished_at = now()
                       WHERE owner = %s AND status = 'queued' AND automatic AND provider = ANY(%s)""",
                    (owner, disabled),
                )
        return session_info()

    @app.post("/api/password")
    def update_password():
        payload = request.get_json()
        user = db().execute("SELECT * FROM users WHERE id = %s", (g.user["id"],)).fetchone()
        old = payload.get("old_password")
        if not isinstance(old, str) or len(old) > 512 or not check_password_hash(user["password_hash"], old):
            abort(400, "当前密码不正确")
        try:
            new_hash = password_hash(payload.get("new_password"))
        except ValueError as error:
            abort(400, str(error))
        updated = db().execute(
            """UPDATE users SET password_hash = %s, session_version = session_version + 1
               WHERE id = %s AND session_version = %s RETURNING id, session_version""",
            (new_hash, user["id"], user["session_version"]),
        ).fetchone()
        if not updated:
            abort(409, "账号已更新，请重新登录")
        start_session(updated)
        return session_info()

    @app.get("/api/notes")
    def list_notes():
        owner = scope(request.args.get("owner"))
        filter_type = request.args.get("kind", "")
        status = request.args.get("status", "active")
        if status not in ("active", "archived", "trash"):
            abort(400, "状态无效")
        if status == "trash" and owner != g.user["id"] and not g.user["is_admin"]:
            abort(403, "只有所有者和管理员可以查看回收站")
        order = {"recent": "accessed_at DESC NULLS LAST, updated_at DESC",
                 "updated": "updated_at DESC", "date": "journal_date DESC NULLS LAST, updated_at DESC"}
        preferred_order = order.get(request.args.get("sort"), order["updated"])
        conditions = ["owner = %s", "status = %s"]
        parameters = [owner, status]
        if filter_type == "journal":
            conditions.append("kind IN ('daily', 'article')")
        elif filter_type == "note":
            conditions.append("kind IN ('knowledge', 'article')")
        elif filter_type:
            conditions.append("kind = %s")
            parameters.append(filter_type)
        if request.args.get("favorite") == "1":
            conditions.append("favorite")
        if "folder" in request.args:
            conditions.append("folder = %s")
            parameters.append(request.args["folder"])
        if request.args.get("tag"):
            conditions.append("%s = ANY(tags)")
            parameters.append(request.args["tag"])
        try:
            limit = min(100, max(1, int(request.args.get("limit", "40"))))
            offset = max(0, int(request.args.get("offset", "0")))
        except ValueError:
            abort(400, "分页参数无效")
        condition = " AND ".join(conditions)
        rows = db().execute(
            f"""SELECT {NOTE_SELECT}, left(btrim(note_index.body), 160) AS snippet
                 FROM notes JOIN note_index ON note_index.note_id = notes.id WHERE {condition}
                 ORDER BY {preferred_order}, notes.id LIMIT %s OFFSET %s""",
            (*parameters, limit + 1, offset),
        ).fetchall()
        return {"notes": rows[:limit], "more": len(rows) > limit}

    @app.get("/api/folders")
    def list_folders():
        owner = scope(request.args.get("owner"))
        return {"folders": note_folders.list_folders(db(), owner)}

    @app.post("/api/folders")
    def create_folder():
        payload = request.get_json()
        owner = g.user["id"]
        try:
            with owner_lock(db(), owner):
                path = note_folders.create(db(), owner, payload.get("parent", ""), payload.get("name"))
        except ValueError as error:
            abort(400, str(error))
        return {"path": path}, 201

    @app.get("/api/materials")
    def list_materials():
        owner = scope(request.args.get("owner"))
        return {"materials": db().execute(
            """SELECT id, source_path, size_bytes, mime FROM vault_assets
               WHERE owner = %s ORDER BY source_path""", (owner,),
        ).fetchall()}

    @app.get("/api/materials/<uuid:asset_id>/file")
    def material_file(asset_id):
        asset = db().execute("SELECT * FROM vault_assets WHERE id = %s", (asset_id,)).fetchone()
        if not asset:
            abort(404, "资料不存在")
        path = vault_assets.asset_path(asset["owner"], asset_id)
        if not path.is_file():
            abort(404, "资料文件暂不可用")
        attachment = request.args.get("download") == "1" or asset["mime"] == "application/octet-stream"
        return send_file(path, mimetype=asset["mime"], as_attachment=attachment,
                         download_name=asset["source_path"].rsplit("/", 1)[-1], conditional=True)

    @app.post("/api/notes")
    def create_note():
        data = request.get_json()
        kind = data.get("kind")
        if kind not in ("daily", "article", "knowledge"):
            abort(400, "笔记类型无效")
        try:
            folder = note_folders.normalize(data.get("folder", "")) if kind != "daily" else ""
        except ValueError as error:
            abort(400, str(error))
        user = g.user["id"]
        connection = db()
        with owner_lock(connection, user):
            ensure_pending(connection, user)
            journal_date = None
            title = "未命名笔记"
            if kind == "daily":
                journal_date = datetime.now(ZoneInfo(g.user["timezone"])).date().isoformat()
                existing = connection.execute(
                    "SELECT id FROM notes WHERE owner = %s AND journal_date = %s AND status <> 'trash'",
                    (user, journal_date),
                ).fetchone()
                if existing:
                    return {"id": existing["id"]}
                title = journal_date
            note_id = uuid_value(data.get("id"))
            previous = connection.execute("SELECT owner, kind FROM notes WHERE id = %s", (note_id,)).fetchone()
            if previous:
                if previous["owner"] == user and previous["kind"] == kind:
                    return {"id": note_id}
                abort(409, "新建标识冲突")
            fields = {"kind": kind, "journal_date": journal_date, "title": title, "folder": folder,
                      "tags": [], "favorite": False, "status": "active", "version": 1}
            synced = storage.enqueue(connection, user, note_id, fields, "", "Create", editor=user)
            return {"id": note_id, "git_pending": not synced}, 201

    @app.get("/api/notes/<uuid:note_id>")
    def get_note(note_id):
        connection = db()
        with locked_note(connection, note_id, shared=True) as row:
            body, version = storage.read_note(row["storage_owner"], note_id)
            if version != row["version"]:
                raise storage.StorageError("Pending write requires recovery")
            git_pending = pending_revision(connection, note_id, version)
            links = get_links(connection, row)
            annotations = ai.annotations(connection, row)
            materials = connection.execute(
                """SELECT a.id, a.source_path, a.size_bytes, a.mime
                   FROM vault_asset_links l JOIN vault_assets a ON a.id = l.asset_id
                   WHERE l.note_id = %s ORDER BY a.source_path""", (note_id,),
            ).fetchall()
            manage = collaboration.can_manage(row)
            imported = manage and connection.execute(
                "SELECT 1 FROM journal_imports WHERE owner = %s AND note_id = %s", (row["storage_owner"], note_id),
            ).fetchone() is not None
            editable = collaboration.can_edit(connection, row)
        return {"note": public_note(row), "body": body, "editable": editable, "can_manage": manage,
                "owned": row["owner"] == g.user["id"], "git_pending": git_pending,
                "annotations": annotations, "imported": imported, "materials": materials, **links}

    @app.post("/api/notes/<uuid:note_id>/images")
    def upload_note_image(note_id):
        connection = db()
        collaboration.require_editor(connection, read_row(connection, note_id))
        request.max_content_length = note_images.MAX_FILE_SIZE + 64 * 1024
        if request.content_length and request.content_length > request.max_content_length:
            abort(413, "图片大小不能超过 16 MB")
        if request.mimetype != "multipart/form-data" or "image" not in request.files:
            abort(400, "请选择要上传的图片")
        name, content = note_images.read_upload(request.files["image"].stream)
        with locked_note(connection, note_id) as note:
            collaboration.require_editor(connection, note)
            if note["status"] == "trash":
                abort(409, "请先恢复笔记再插入图片")
            note_images.store_image(note, name, content)
        return {"url": url_for("get_note_image", note_id=note_id, name=name)}, 201

    @app.get("/api/notes/<uuid:note_id>/images/<name>")
    def get_note_image(note_id, name):
        asset = note_images.ASSET.fullmatch(name)
        if not asset:
            abort(404, "图片不存在")
        note = read_row(db(), note_id)
        path = note_images.image_path(note, name)
        if not path.is_file():
            abort(404, "图片不存在")
        return send_file(path, mimetype=note_images.MIME[asset[1]], conditional=True)

    @app.get("/api/notes/<uuid:note_id>/original")
    def import_original(note_id):
        connection = db()
        with locked_note(connection, note_id, shared=True) as row:
            collaboration.require_manager(row)
            info = connection.execute(
                "SELECT source_path FROM journal_imports WHERE owner = %s AND note_id = %s", (row["storage_owner"], note_id),
            ).fetchone()
            original = storage.import_path(row["storage_owner"], note_id)
            if not info or not original.is_file():
                abort(404, "没有迁移原件")
            return send_file(original, as_attachment=True, download_name=info["source_path"].rsplit("/", 1)[-1],
                             mimetype="text/markdown")

    @app.post("/api/notes/<uuid:note_id>/position")
    def position(note_id):
        row = read_row(db(), note_id)
        if row["owner"] != g.user["id"]:
            abort(403, "只能更新本人笔记的阅读位置")
        value = request.get_json().get("position", 0)
        if type(value) is not int or not 0 <= value <= 2_000_000:
            abort(400, "阅读位置无效")
        db().execute(
            "UPDATE notes SET accessed_at = now(), read_position = %s WHERE id = %s AND owner = %s",
            (value, note_id, g.user["id"]),
        )
        return {}, 200

    @app.patch("/api/notes/<uuid:note_id>")
    def edit_note(note_id):
        data = request.get_json()
        connection = db()
        with locked_note(connection, note_id) as row:
            collaboration.require_editor(connection, row)
            if data.keys() & {"favorite", "status"}:
                collaboration.require_manager(row)
            owner = row["owner"]
            ensure_pending(connection, owner)
            row = read_row(connection, note_id)
            collaboration.require_editor(connection, row)
            original_body, _version = storage.read_note(row["storage_owner"], note_id)
            fields = storage.note_fields(row)
            reason = "Edit"
            if "restore_version" in data:
                previous_version = data["restore_version"]
                if type(previous_version) is not int:
                    abort(400, "版本无效")
                previous = find_revision(connection, note_id, previous_version)
                body, _version = storage.read_note(row["storage_owner"], note_id, previous["git_commit"])
                fields["title"] = previous["title"]
                reason = "Restore"
            else:
                body = update_body(data, original_body)
                update_fields(data, fields)
            if original_body == body and storage.note_fields(row) == fields:
                return {"note": public_note(row), "git_pending": pending_revision(connection, note_id, row["version"]),
                        **get_links(connection, row)}
            if type(data.get("version")) is not int or data["version"] != row["version"]:
                return jsonify(error="其他页面已修改这篇笔记，当前内容仍保留在编辑器中", current_version=row["version"]), 409
            if fields["kind"] == "daily" and fields["status"] != "trash":
                duplicate = connection.execute(
                    """SELECT id FROM notes WHERE owner = %s AND journal_date = %s
                       AND id <> %s AND status <> 'trash'""", (owner, row["journal_date"], note_id),
                ).fetchone()
                if duplicate:
                    abort(409, "同日已有一篇记录。移入回收站后可恢复此篇")
            previous_text = ai.effective_text(connection, note_id)
            fields["version"] += 1
            synced = storage.enqueue(connection, owner, note_id, fields, body, reason, editor=g.user["id"])
            row = read_row(connection, note_id)
            if reason == "Edit" and original_body != body:
                try:
                    ai.schedule_after_edit(connection, row, previous_text, ai.effective_text(connection, note_id))
                except psycopg.Error:
                    app.logger.warning("AI scheduling failed for note %s", note_id)
            return {"note": public_note(row), "git_pending": not synced, **get_links(connection, row)}

    @app.get("/api/notes/<uuid:note_id>/versions")
    def versions(note_id):
        connection = db()
        read_row(connection, note_id)
        rows = connection.execute(
            """SELECT version, title, reason, r.created_at, (git_commit IS NOT NULL) AS available, u.username AS editor
               FROM note_revisions r LEFT JOIN users u ON u.id = r.editor
               WHERE note_id = %s ORDER BY version DESC LIMIT 200""", (note_id,),
        ).fetchall()
        return {"versions": rows}

    @app.get("/api/notes/<uuid:note_id>/versions/<int:version>")
    def get_version(note_id, version):
        connection = db()
        with locked_note(connection, note_id, shared=True) as row:
            revision = find_revision(connection, note_id, version)
            text, _version = storage.read_note(row["storage_owner"], note_id, revision["git_commit"])
        return {"body": text, "title": revision["title"], "version": version}

    @app.get("/api/search")
    def search():
        owner = None if request.args.get("family") == "1" else scope(request.args.get("owner"))
        exclude = request.args.get("others_of")
        exclude = uuid_value(exclude) if owner is None and exclude else None
        query = request.args.get("q", "").strip()[:200]
        if not query:
            return {"notes": []}
        kind = request.args.get("kind")
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        rows = db().execute(
            """SELECT notes.id, owner, users.username AS owner_name, kind, notes.title, folder, tags, journal_date::text, updated_at,
                      CASE WHEN match.position > 0 THEN
                          substring(note_index.body FROM greatest(1, match.position - 45) FOR 145)
                      ELSE left(note_index.body, 145) END AS snippet
               FROM notes JOIN note_index ON note_index.note_id = notes.id
               JOIN users ON users.id = notes.owner
               CROSS JOIN LATERAL (SELECT strpos(lower(note_index.body), lower(%s)) AS position) match
               WHERE (%s::uuid IS NULL OR owner = %s) AND status = 'active'
                 AND (%s::uuid IS NULL OR owner <> %s)
                 AND (%s::text IS NULL OR kind = %s OR (%s = 'note' AND kind IN ('article', 'knowledge')))
                 AND (note_index.title ILIKE %s OR note_index.body ILIKE %s)
               ORDER BY (note_index.title ILIKE %s) DESC, updated_at DESC LIMIT 60""",
            (query, owner, owner, exclude, exclude, kind, kind, kind, pattern, pattern, pattern),
        ).fetchall()
        return {"notes": rows}

    @app.get("/api/graph")
    def graph():
        owner = scope(request.args.get("owner"))
        family = request.args.get("family") == "1"
        connection = db()
        if request.args.get("summary") == "1":
            return connection.execute(
                """SELECT (SELECT count(*) FROM notes WHERE (%s OR owner = %s) AND status = 'active') AS notes,
                   (SELECT count(DISTINCT (l.source, l.target)) FROM visible_note_edges l JOIN notes s ON l.source = s.id
                    JOIN notes t ON l.target = t.id
                    WHERE (%s OR s.owner = %s OR t.owner = %s) AND s.status = 'active' AND t.status = 'active') AS links""",
                (family, owner, family, owner, owner),
            ).fetchone()
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            nodes = connection.execute(
                """SELECT n.id, n.title, n.kind, u.username AS owner_name FROM notes n JOIN users u ON u.id = n.owner
                   WHERE n.status = 'active' AND (%s OR n.owner = %s)
                   ORDER BY n.updated_at DESC LIMIT 2001""", (family, owner),
            ).fetchall()
            base_ids = [node["id"] for node in nodes[:2000]]
            if not family and len(nodes) <= 2000:
                nodes.extend(connection.execute(
                    """WITH peers AS (
                         SELECT target AS id FROM visible_note_edges WHERE source = ANY(%s)
                         UNION SELECT source AS id FROM visible_note_edges WHERE target = ANY(%s)
                         UNION SELECT (payload->>'target_id')::uuid FROM ai_suggestions
                           WHERE %s AND kind = 'link' AND status = 'pending' AND source = ANY(%s) AND owner = %s
                       )
                       SELECT n.id, n.title, n.kind, u.username AS owner_name
                       FROM peers JOIN notes n USING (id) JOIN users u ON u.id = n.owner
                       WHERE n.status = 'active' AND n.owner <> %s
                       ORDER BY n.updated_at DESC LIMIT %s""",
                    (base_ids, base_ids, owner == g.user["id"], base_ids, owner, owner, 2001 - len(nodes)),
                ).fetchall())
            visible_ids = [node["id"] for node in nodes[:2000]]
            links = connection.execute(
                """SELECT DISTINCT source, target FROM visible_note_edges
                   WHERE source = ANY(%s) AND target = ANY(%s) AND (source = ANY(%s) OR target = ANY(%s))
                   ORDER BY source, target LIMIT 15001""", (visible_ids, visible_ids, base_ids, base_ids),
            ).fetchall()
            suggestions = []
            if family or owner == g.user["id"]:
                suggestions = connection.execute(
                    """SELECT DISTINCT ON (s.source, target.id)
                              s.source, target.id AS target, s.id AS suggestion
                       FROM ai_suggestions s JOIN notes n ON n.id = s.source
                       JOIN notes target ON target.id = (s.payload->>'target_id')::uuid
                       WHERE s.owner = %s AND s.kind = 'link' AND s.status = 'pending'
                         AND n.version = s.source_version AND n.owner = s.owner
                         AND target.owner = coalesce((s.payload->>'target_owner')::uuid, s.owner)
                         AND (NOT (s.payload ? 'target_version') OR target.version = (s.payload->>'target_version')::int)
                         AND s.source = ANY(%s) AND target.id = ANY(%s)
                         AND NOT EXISTS (SELECT 1 FROM visible_note_edges e
                                         WHERE e.source = s.source AND e.target = target.id)
                       ORDER BY s.source, target.id, s.created_at DESC LIMIT 2000""",
                    (g.user["id"], visible_ids, visible_ids),
                ).fetchall()
        return {"nodes": nodes[:2000], "links": links[:15000], "suggested": suggestions,
                "truncated": len(nodes) > 2000 or len(links) > 15000}

    @app.cli.command("ai-worker")
    def ai_worker_cli():
        ai.worker()

    @app.cli.command("migrate")
    def migrate_cli():
        storage.migrate()

    @app.cli.command("bootstrap")
    def bootstrap_cli():
        with storage.connect() as connection, owner_lock(connection, "accounts"):
            if connection.execute("SELECT 1 FROM users WHERE is_admin LIMIT 1").fetchone():
                return
            create_account(connection, os.environ.get("APP_USERNAME", "admin"),
                           os.environ.get("APP_PASSWORD", ""), os.environ.get("APP_TIMEZONE", "UTC"), True)
        click.echo("Initial administrator created")

    @app.cli.command("reset-password")
    @click.argument("username")
    @click.password_option()
    def reset_password(username, password):
        digest = password_hash(password)
        with storage.connect() as connection:
            changed = connection.execute(
                "UPDATE users SET password_hash = %s, session_version = session_version + 1 WHERE username = %s",
                (digest, username.lower()),
            ).rowcount
            if not changed:
                raise click.ClickException("Unknown user")
        click.echo("Password changed")

    @app.cli.command("recover")
    def recover_cli():
        with storage.connect() as connection:
            users = connection.execute("SELECT DISTINCT owner FROM note_operations").fetchall()
            for user in users:
                with owner_lock(connection, user["owner"]):
                    try:
                        if not storage.drain(connection, user["owner"]):
                            click.echo(f"Git recovery remains pending for {user['owner']}", err=True)
                    except storage.StorageError:
                        click.echo(f"Markdown recovery remains pending for {user['owner']}", err=True)

    return app


def password_hash(password):
    if not isinstance(password, str) or not 10 <= len(password) <= 512:
        raise ValueError("密码长度需在 10 至 512 个字符之间")
    return generate_password_hash(password)


def create_account(connection, username, password, timezone, is_admin=False):
    if not isinstance(username, str) or not USERNAME.fullmatch(username.strip()):
        raise ValueError("用户名需为 2 至 48 位英文、数字、点、下划线或连字符")
    ZoneInfo(timezone)
    connection.execute(
        "INSERT INTO users (id, username, password_hash, timezone, is_admin) VALUES (%s, %s, %s, %s, %s)",
        (uuid4(), username.strip().lower(), password_hash(password), timezone, is_admin),
    )


def start_session(user):
    session.clear()
    session.permanent = True
    session["user"] = str(user["id"])
    session["session_version"] = user["session_version"]
    session["csrf"] = token_urlsafe(32)
    g.user = db().execute(
        "SELECT id, username, is_admin, session_version, timezone, theme, ai_auto, ai_openai_auto FROM users WHERE id = %s",
        (user["id"],),
    ).fetchone()


def uuid_value(value):
    try:
        return UUID(str(value))
    except ValueError:
        abort(400, "标识无效")


def scope(value):
    if not value:
        return g.user["id"]
    owner = uuid_value(value)
    if not db().execute("SELECT 1 FROM users WHERE id = %s", (owner,)).fetchone():
        abort(404, "家庭成员不存在")
    return owner


def read_row(connection, note_id):
    row = connection.execute(
        f"""SELECT {NOTE_SELECT}, notes.storage_owner, users.username AS owner_name FROM notes
            JOIN users ON users.id = notes.owner WHERE notes.id = %s""",
        (note_id,),
    ).fetchone()
    if not row or row["status"] == "trash" and not collaboration.can_manage(row):
        abort(404, "这篇笔记不存在或已移入回收站")
    return row


@contextmanager
def locked_note(connection, note_id, *, shared=False):
    while True:
        owner = read_row(connection, note_id)["owner"]
        with owner_lock(connection, owner, shared=shared):
            row = read_row(connection, note_id)
            if row["owner"] == owner:
                yield row
                return


def public_note(row):
    return {key: value for key, value in row.items() if key != "storage_owner"}


def update_body(data, current):
    body = data.get("body", current)
    if not isinstance(body, str) or len(body.encode("utf-8")) > storage.MAX_BODY_BYTES or "\0" in body:
        abort(400, "正文格式无效或超出 1 MB")
    return body.replace("\r\n", "\n").replace("\r", "\n")


def update_fields(data, fields):
    if "title" in data:
        value = data["title"]
        if not isinstance(value, str) or len(value) > 200 or "\0" in value:
            abort(400, "标题无效")
        fields["title"] = value.strip()
    if "folder" in data and fields["kind"] != "daily":
        try:
            fields["folder"] = note_folders.normalize(data["folder"])
        except ValueError as error:
            abort(400, str(error))
    if not fields["title"]:
        fields["title"] = fields["journal_date"] if fields["kind"] == "daily" else "未命名笔记"
    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list) or len(tags) > 30 or any(not isinstance(tag, str) or len(tag) > 40 or "\0" in tag for tag in tags):
            abort(400, "标签无效")
        fields["tags"] = list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))
    if "favorite" in data:
        if type(data["favorite"]) is not bool:
            abort(400, "收藏状态无效")
        fields["favorite"] = data["favorite"]
    if "status" in data:
        if data["status"] not in ("active", "archived", "trash"):
            abort(400, "状态无效")
        fields["status"] = data["status"]


def get_links(connection, row):
    result = {}
    for label, source, target in (("outgoing", "source", "target"), ("incoming", "target", "source")):
        result[label] = connection.execute(
            f"""SELECT DISTINCT n.id, n.title, n.kind, n.status, u.username AS owner_name
                FROM visible_note_edges l JOIN notes n ON n.id = l.{target} JOIN users u ON u.id = n.owner
                WHERE l.{source} = %s AND (n.status <> 'trash' OR n.owner = %s OR %s)
                ORDER BY n.title LIMIT 100""",
            (row["id"], g.user["id"], g.user["is_admin"]),
        ).fetchall()
    return result


def pending_revision(connection, note_id, version):
    return connection.execute(
        "SELECT git_commit IS NULL AS pending FROM note_revisions WHERE note_id = %s AND version = %s",
        (note_id, version),
    ).fetchone()["pending"]


def ensure_pending(connection, owner):
    if not storage.drain(connection, owner):
        raise storage.StorageError("Git recovery is pending")


def find_revision(connection, note_id, version):
    revision = connection.execute(
        "SELECT * FROM note_revisions WHERE note_id = %s AND version = %s", (note_id, version),
    ).fetchone()
    if not revision:
        abort(404, "历史版本不存在")
    if not revision["git_commit"]:
        abort(409, "该历史版本尚待记录")
    return revision
