"""Run against a disposable Compose project with a bootstrapped admin."""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf = ""

    def request(self, path, method="GET", data=None, expected=200, csrf=True):
        headers = {"Content-Type": "application/json"}
        if csrf:
            headers["X-CSRF-Token"] = self.csrf
        payload = None if data is None else json.dumps(data).encode()
        request = Request(self.base + path, data=payload, headers=headers, method=method)
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            assert response.code == expected, (path, response.code, expected, result)
        if "csrf" in result:
            self.csrf = result["csrf"]
        return result

    def api(self, path, *args, **kwargs):
        return self.request("/api" + path, *args, **kwargs)

    def login(self, username, password):
        self.api("/session")
        return self.api("/login", "POST", {"username": username, "password": password})["user"]


def verify(client, note_id):
    note = client.api(f"/notes/{note_id}")
    assert note["body"].startswith("认知科学")
    assert note["note"]["title"] == "学习日志"
    assert note["outgoing"][0]["title"] == "间隔重复"


def household_permissions(admin, first, first_account):
    def member():
        username, password = "collab-" + uuid4().hex[:10], uuid4().hex
        admin.api("/members", "POST", {"username": username, "password": password}, expected=201)
        client = Client(admin.base)
        return client, client.login(username, password)

    second, second_account = member()
    third, third_account = member()

    def create(client, kind="knowledge"):
        note_id = str(uuid4())
        client.api("/notes", "POST", {"id": note_id, "kind": kind}, expected=201)
        return "/notes/" + note_id

    source = create(first)
    target = create(second)
    src, dst = source.rsplit("/", 1)[1], target.rsplit("/", 1)[1]
    first.api(source, "PATCH", {"version": 1, "title": "协作源笔记", "body": "初稿", "folder": "归类"})
    admin.api(source, "PATCH", {"version": 2, "body": "管理员修订"})
    assert third.api(source)["editable"] is False
    grants = source + "/editors/"
    second.api(grants + third_account["id"], "PUT", {}, expected=403)
    first.api(grants + second_account["id"], "PUT", {})
    first.api(grants + third_account["id"], "PUT", {})
    second.api(source, "PATCH", {"version": 3, "status": "trash"}, expected=403)
    first.api(grants + second_account["id"], "DELETE", {})
    second.api(source, "PATCH", {"version": 3, "body": "授权已撤销"}, expected=403)
    third.api(source, "PATCH", {"version": 3, "body": "协作者更新", "folder": "共享/资料"})
    assert first.api(source)["note"]["folder"] == "共享/资料"
    third.api(source, "PATCH", {"version": 4, "restore_version": 2})
    assert first.api(source + "/versions")["versions"][0]["editor"] == third_account["username"]
    first.api(source, "PATCH", {"version": 5, "body": f"[普通超链接]({target})"})
    assert not third.api(source)["outgoing"]

    link_requests = source + "/household-requests"
    transfer_payload = {"kind": "transfer", "member": second_account["id"]}
    assert first.api(link_requests, "POST", {"kind": "link", "target": dst}, expected=201)["status"] == "pending"
    incoming = second.api("/household-requests")["requests"][0]
    second.api("/household-requests/" + incoming["id"], "POST", {"action": "approve"})
    edge = {"source": src, "target": dst}
    assert edge in first.api("/graph")["links"] and edge in third.api("/graph?family=1")["links"]
    assert third.api(source)["outgoing"][0]["id"] == dst
    assert third.api(target)["incoming"][0]["id"] == src

    request = first.api(link_requests, "POST", transfer_payload, expected=201)
    transfer = "/household-requests/" + request["id"]
    third.api(transfer, "POST", {"action": "approve"}, expected=404)
    first.api(transfer, "POST", {"action": "approve"}, expected=403)
    assert first.api(source)["note"]["owner"] == first_account["id"]
    second.api(transfer, "POST", {"action": "approve"})
    second.api(transfer, "POST", {"action": "approve"})
    assert second.api(source)["note"]["owner"] == second_account["id"]
    assert len(second.api(source + "/editors")["editors"]) == 1 and third.api(source)["editable"]
    assert first.api(source)["editable"] is False and not first.api("/notes")["notes"]
    assert second.api(source + "/versions/2")["body"] == "初稿"
    assert third.api(source)["outgoing"][0]["id"] == dst
    third.api(source, "PATCH", {"version": 6, "body": "移交后的协作更新"})
    assert second.api(source + "/versions/7")["body"] == "移交后的协作更新"
    assert edge in second.api("/graph")["links"]

    daily = create(first, "daily")
    first.api(daily + "/editors/" + second_account["id"], "PUT", {})
    second.api(daily, "PATCH", {"version": 1, "body": "协作 Journal"})
    first.api(daily + "/household-requests", "POST", transfer_payload, expected=409)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("--verify", help="check an existing note after a container restart")
    options = parser.parse_args()
    admin_password = os.environ["SMOKE_APP_PASSWORD"]
    admin = Client(options.base)
    direct = "/notes/" + str(uuid4())
    admin.api(direct, expected=401)
    user = admin.login("admin", admin_password)
    assert user["is_admin"]
    assert not user["ai_auto"] and not user["ai_openai_auto"]
    if options.verify:
        verify(admin, options.verify)
        print("Note, PostgreSQL index, and links survived container restart")
        return

    suffix = uuid4().hex[:8]
    member_name = f"family-{suffix}"
    member_password = uuid4().hex
    admin.api("/members", "POST", {"username": member_name, "password": member_password}, expected=201)
    member = Client(options.base)
    other = member.login(member_name, member_password)
    assert not other["is_admin"]
    member.api("/members", "POST", {"username": "test", "password": member_password}, expected=403)
    member.api("/notes", "POST", {"id": str(uuid4()), "kind": "article"}, expected=403, csrf=False)
    assert not member.api("/notes")["notes"]
    assert not member.api("/graph")["nodes"]

    def save_daily(_):
        client = Client(options.base)
        client.login("admin", admin_password)
        request_id = str(uuid4())
        request = {"id": request_id, "kind": "daily"}
        try:
            return client.api("/notes", "POST", request, expected=201)["id"]
        except AssertionError as error:
            _, result_code, _, result = error.args[0]
            assert result_code == 200, error
            return result["id"]

    with ThreadPoolExecutor(max_workers=2) as threads:
        first, second = threads.map(save_daily, range(2))
    assert first == second

    article_id = str(uuid4())
    article = "/notes/" + article_id
    concept_id = str(uuid4())
    concept = "/notes/" + concept_id
    admin.api("/notes", "POST", {"id": article_id, "kind": "article"}, expected=201)
    admin.api("/notes", "POST", {"id": concept_id, "kind": "knowledge"}, expected=201)
    admin.api("/notes", "POST", {"id": concept_id, "kind": "knowledge"})
    admin.api(concept, "PATCH", {"version": 1, "title": "间隔重复", "folder": "学习", "tags": ["记忆"], "favorite": True})
    text = f"认知科学与 **长期记忆** [间隔重复]({concept})。\n\n- [ ] 复习\n\n"
    change = {"version": 1, "title": "学习日志", "body": text}
    recorded = admin.api(article, "PATCH", change)
    assert recorded["note"]["version"] == 2
    identical = admin.api(article, "PATCH", change)
    assert identical["note"]["version"] == 2
    assert admin.api(concept)["incoming"][0]["id"] == article_id
    admin.api(article, "PATCH", {"version": 1, "body": "其他标签页"}, expected=409)
    assert admin.api(article)["body"] == text
    assert not member.api("/search?" + urlencode({"q": "认知科学"}))["notes"]
    assert member.api("/search?" + urlencode({"owner": user["id"], "q": "认知科学"}))["notes"][0]["id"] == article_id
    shared = member.api(article)
    assert shared["editable"] is False and shared["note"]["owner_name"] == "admin"
    member.api(article + "/position", "POST", {"position": 10}, expected=403)
    member.api(article, "PATCH", {"version": 2, "body": "请勿修改"}, expected=403)
    family_graph = member.api("/graph?" + urlencode({"owner": user["id"]}))
    assert {"source": article_id, "target": concept_id} in family_graph["links"]
    initial = admin.api(article + "/versions/1")
    assert initial["body"] == ""
    assert admin.api(article + "/versions/2")["body"] == text
    admin.api(article, "PATCH", {"version": 2, "title": "修改后的标题", "body": "新内容"})
    restored = admin.api(article, "PATCH", {"version": 3, "restore_version": 2})
    assert restored["note"]["version"] == 4
    assert admin.api(article)["body"] == text
    admin.api(concept, "PATCH", {"version": 2, "status": "trash"})
    member.api(concept, expected=404)
    member.api(concept + "/versions/2", expected=404)
    assert not member.api(article)["outgoing"]
    assert admin.api(article)["outgoing"][0]["status"] == "trash"
    admin.api(concept, "PATCH", {"version": 3, "status": "active"})

    verify(admin, article_id)
    updated_password = uuid4().hex
    another_session = Client(options.base)
    another_session.login(member_name, member_password)
    member.api("/password", "POST", {"old_password": member_password, "new_password": updated_password})
    another_session.api("/notes", expected=401)
    assert member.api("/settings", "PATCH", {"theme": "dark"})["user"]["theme"] == "dark"
    household_permissions(admin, member, other)
    reset = f"/members/{other['id']}/password"
    member.api(reset, "POST", {"password": member_password}, expected=403)
    admin.api(reset, "POST", {"password": member_password})
    member.api("/notes", expected=401)
    member.login(member_name, member_password)
    print(article_id)


if __name__ == "__main__":
    main()
