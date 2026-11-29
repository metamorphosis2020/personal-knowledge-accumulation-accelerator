"""Exercise immutable inline uploads against a disposable Compose database."""
import os
from io import BytesIO
from uuid import uuid4

from PIL import Image

from app import create_app
from app.note_images import MAX_FILE_SIZE


def sign_in(app, username, password):
    client = app.test_client()
    csrf = client.get("/api/session").json["csrf"]
    response = client.post("/api/login", headers={"X-CSRF-Token": csrf},
                           json={"username": username, "password": password})
    assert response.status_code == 200
    return client, {"X-CSRF-Token": response.json["csrf"]}


def upload(client, headers, path, content, filename="图片.png"):
    return client.post(path + "/images", data={"image": (BytesIO(content), filename)},
                       headers=headers, content_type="multipart/form-data")


def run():
    app = create_app()
    owner, headers = sign_in(app, "admin", os.environ["APP_PASSWORD"])
    username, password = "reader-" + uuid4().hex[:10], uuid4().hex
    assert owner.post("/api/members", headers=headers,
                      json={"username": username, "password": password}).status_code == 201
    reader, reader_headers = sign_in(app, username, password)
    dimensions = (1200, 700)
    with BytesIO() as buffer:
        Image.frombytes("RGB", dimensions, os.urandom(3 * dimensions[0] * dimensions[1])).save(buffer, "PNG")
        content = buffer.getvalue()
    assert len(content) > app.config["MAX_CONTENT_LENGTH"]
    for kind in ("article", "daily"):
        note_id = str(uuid4())
        path = "/api/notes/" + note_id
        created = owner.post("/api/notes", headers=headers, json={"id": note_id, "kind": kind})
        assert created.status_code == 201
        assert upload(owner, {}, path, content).status_code == 403
        assert upload(reader, reader_headers, path, content).status_code == 403
        first = upload(owner, headers, path, content, filename="clipboard.bin")
        assert first.status_code == 201, first.json
        url = first.json["url"]
        assert url.startswith(path + "/images/") and url.endswith(".png")
        assert upload(owner, headers, path, content).json["url"] == url
        assert app.test_client().get(url).status_code == 401
        response = reader.get(url)
        assert response.data == content and response.mimetype == "image/png"
        assert response.headers["X-Content-Type-Options"] == "nosniff"

        body = f"开头\n\n![正文图片]({url})\n\n后续段落。"
        saved = owner.patch(path, headers=headers, json={"version": 1, "body": body})
        assert saved.status_code == 200 and reader.get(path).json["body"] == body
        assert owner.patch(path, headers=headers, json={"version": 2, "body": "移除正文插图"}).status_code == 200
        assert owner.get(path + "/versions/2").json["body"] == body
        assert owner.get(url).data == content
        restored = owner.patch(path, headers=headers, json={"version": 3, "restore_version": 2})
        assert restored.status_code == 200 and reader.get(path).json["body"] == body
        assert owner.patch(path, headers=headers, json={"version": 4, "status": "trash"}).status_code == 200
        assert reader.get(url).status_code == 404 and owner.get(url).status_code == 200
        assert upload(owner, headers, path, content).status_code == 409

    third = str(uuid4())
    path = "/api/notes/" + third
    assert owner.post("/api/notes", headers=headers, json={"id": third, "kind": "knowledge"}).status_code == 201
    assert upload(owner, headers, path, b"<svg onload='alert(1)'></svg>").status_code == 400
    assert upload(owner, headers, path, b"x" * (MAX_FILE_SIZE + 1)).status_code == 413
    assert owner.post(path + "/images", headers=headers, json={"image": "data:image/png"}).status_code == 400
    url = upload(owner, headers, path, content).json["url"]
    original = f"原文 ![图片]({url})"
    assert owner.patch(path, headers=headers, json={"version": 1, "body": original}).status_code == 200
    recipient = reader.get("/api/session").json["user"]["id"]
    transfer = owner.post(path + "/household-requests", headers=headers, json={"kind": "transfer", "member": recipient})
    assert transfer.status_code == 201
    accepted = reader.post("/api/household-requests/" + transfer.json["id"], headers=reader_headers,
                           json={"action": "approve"})
    assert accepted.status_code == 200 and reader.get(url).data == content
    assert upload(reader, reader_headers, path, content).json["url"] == url
    assert reader.patch(path, headers=reader_headers, json={"version": 2, "body": "新版本"}).status_code == 200
    assert reader.get(path + "/versions/2").json["body"] == original
    assert reader.patch(path, headers=reader_headers, json={"version": 3, "restore_version": 2}).status_code == 200
    assert reader.get(path).json["body"] == original
    print("Verified inline uploads, family visibility, transfer of images, and Git history.")


if __name__ == "__main__":
    run()
