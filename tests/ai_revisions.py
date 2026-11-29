"""Run only against a disposable database, with its worker stopped."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app import ai, ai_evidence, ai_provider, create_app, storage


def signed_in(app, username, password):
    client = app.test_client()
    csrf = client.get("/api/session").json["csrf"]
    login = client.post("/api/login", json={"username": username, "password": password},
                        headers={"X-CSRF-Token": csrf})
    assert login.status_code == 200, login.json
    csrf = login.json["csrf"]

    def api(path, method="GET", data=None, expected=200):
        response = client.open("/api" + path, method=method, json=data, headers={"X-CSRF-Token": csrf})
        assert response.status_code == expected, (path, response.status_code, response.json)
        return response.json

    return api


def new_note(api, kind, **fields):
    note_id = str(uuid4())
    api("/notes", "POST", {"id": note_id, "kind": kind}, expected=201)
    path = f"/notes/{note_id}"
    return path, api(path, "PATCH", {"version": 1, **fields})["note"]["version"]


def model_reply(url, excerpt):
    answer = {
        "summary": "补全了条目。", "knowledge": [], "links": [], "questions": [], "corrections": [],
        "revision": {"title": "通用概念", "body": "## 定义\n\n示例正文。\n", "reason": "补全定义", "source_urls": [url]},
        "sources": [{"url": url, "excerpt": excerpt}],
    }
    return {"status": "completed", "usage": {"input_tokens": 27, "output_tokens": 19},
            "output": [{"type": "web_search_call", "status": "completed",
                        "action": {"type": "search", "sources": [{"type": "url", "url": url}]}},
                       {"type": "message", "content": [{"type": "output_text", "text": json.dumps(answer)}]}]}


def test_chat(app, admin, source):
    requests = []

    class FakeChat(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), payload))
            answer = {"summary": "这是兼容模型返回的分析。", "knowledge": [], "corrections": [], "links": [],
                      "questions": [], "sources": [], "revision": {"title": "", "body": "", "reason": "", "source_urls": []}}
            result = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
                      "usage": {"prompt_tokens": 16, "completion_tokens": 8}}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

        def log_message(self, *_args):
            pass

    with HTTPServer(("127.0.0.1", 0), FakeChat) as listener:
        thread = Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{listener.server_port}/v1"
            config = admin("/ai/providers", "PATCH", {"provider": "openai", "model": "@example/arbitrary-model",
                           "base_url": base + "/", "protocol": "chat", "web_search": True, "json_mode": False})
            assert config["base_url"] == base and not config["web_search"] and not config["has_key"]
            admin("/ai" + source + "/jobs", "POST", {"research": True}, expected=400)
            job_id = admin("/ai" + source + "/jobs", "POST", {"instruction": "检查补全后的笔记。"}, expected=202)["id"]
            with app.app_context(), storage.connect() as db:
                job = ai.take(db, codex_ready=False)
                assert str(job["id"]) == job_id and not job["research"]
                ai.process(db, job)
        finally:
            listener.shutdown()
            thread.join()
    path, auth, payload = requests[0]
    assert path == "/v1/chat/completions" and auth is None
    assert payload["model"] == "@example/arbitrary-model" and "response_format" not in payload and "tools" not in payload
    assert "检查补全后的笔记" in payload["messages"][-1]["content"]
    job = next(job for job in admin("/ai/jobs")["jobs"] if job["id"] == job_id)
    assert job["status"] == "completed" and job["usage"] == {"input_tokens": 16, "output_tokens": 8}


def fact_reply(original, replacement, url):
    return {"answer": {
        "summary": "存在需要修订的表述。",
        "sources": [{"url": url, "excerpt": "This excerpt could not be corroborated in the published text."}],
        "questions": [], "links": [],
        "knowledge": [{"title": "知识草稿", "body": "整理后的正文。", "folder": "公开知识", "reason": "测试",
                       "source_urls": [url]}],
        "corrections": [{"original": original, "correction": "该句需要核实。", "replacement": replacement,
                         "source_urls": [url]}],
    }, "opened": {}, "searches": 0}


def run_fact_analysis(app, admin, note, result, options=None):
    job = admin("/ai" + note + "/jobs", "POST", options or {}, expected=202)
    with app.app_context(), storage.connect() as db, patch.object(ai, "run_provider", return_value=result) as provider:
        pending = ai.take(db, codex_ready=False)
        assert str(pending["id"]) == job["id"]
        ai.process(db, pending)
        provider.assert_called_once()
    tasks = admin("/ai/jobs?note=" + note.split("/")[-1])["jobs"]
    assert tasks[0]["status"] == "completed"
    return tasks[0]["result"]


def test_fact_workflow(app, admin, reader, daily):
    admin("/ai/providers", "PATCH", {"provider": "openai", "model": "gpt-5-mini", "protocol": "responses",
                                   "base_url": "https://api.openai.com/v1", "api_key": "synthetic-fact-test-key"})
    original = "测试的绝对化断言。"
    replacement = "该说法尚待可靠来源核实。"
    image_ref = "![保留插图](/api/notes/example/images/diagram.png)"
    oversized_quote = "字" * 651
    _, oversized = ai.format_output(
        fact_reply(oversized_quote, replacement, "https://example.com/facts"),
        {"kind": "analysis"}, {"kind": "article", "title": "测试"}, oversized_quote, [],
    )
    assert all(kind not in {"revision", "correction"} for kind, _ in oversized)
    suffix = "\n\n资料\n" + image_ref + "\n\n" + "末尾正文。\n" * 2800
    body = "原文开头。\n\n" + original + suffix
    assert len(body.encode()) > ai.MAX_REVISION_BYTES
    note, version = new_note(admin, "article", title="需核正的示例笔记", body=body, folder="公开知识")
    url = "https://example.com/facts"
    assert run_fact_analysis(app, admin, note, fact_reply(original, replacement, url))["revision_pending"]
    query = "/ai/review?note=" + note.split("/")[-1]
    cards = {item["kind"]: item for item in admin(query)["suggestions"]}
    draft, assessment, knowledge = (cards[kind] for kind in ("revision", "correction", "knowledge"))
    assert assessment["has_fact_revision"]
    assert draft["payload"]["citation_gap"] and draft["payload"]["unchecked_urls"] == [url]
    proposed = draft["payload"]["body"]
    assert proposed == "原文开头。\n\n" + replacement + suffix
    assert admin(note)["body"] == body
    reader(f"/ai/review/{draft['id']}", "POST", {"action": "approve", "revision": draft["revision"]}, expected=404)
    reader(f"/ai/review/{assessment['id']}/revise", "POST", {}, expected=404)
    knowledge_id = admin(f"/ai/review/{knowledge['id']}", "POST",
                         {"action": "approve", "revision": knowledge["revision"]})["note_id"]
    assert admin("/notes/" + knowledge_id)["body"].startswith("整理后的正文。")
    edited = proposed.replace(replacement, "作者核实后改写。", 1)
    updated = admin(f"/ai/review/{draft['id']}", "POST", {"action": "edit", "revision": draft["revision"],
                    "title": draft["payload"]["title"], "body": edited})
    assert admin(note)["body"] == body
    assert admin(f"/ai/review/{draft['id']}", "POST", {"action": "approve", "revision": updated["revision"]})["note_id"] == note.split("/")[-1]
    assert reader(note)["body"] == edited and admin(note + f"/versions/{version}")["body"] == body

    legacy, _ = new_note(admin, "article", title="历史事实校验示例", body=original)
    result = fact_reply(original, "", url)
    del result["answer"]["corrections"][0]["replacement"]
    assert not run_fact_analysis(app, admin, legacy, result).get("revision_pending")
    correction = admin("/ai/review?kind=correction&note=" + legacy.split("/")[-1])["suggestions"][0]
    assert not correction["has_fact_revision"]
    route = f"/ai/review/{correction['id']}/revise"
    job = admin(route, "POST", {}, expected=202)
    assert admin(route, "POST", {}, expected=202) == job
    with app.app_context(), storage.connect() as db:
        task = ai.take(db, codex_ready=False)
        assert str(task["id"]) == job["id"] and task["kind"] == "revise"
        assert original in task["instruction"]
        db.execute("UPDATE ai_jobs SET status = 'cancelled' WHERE id = %s", (task["id"],))
    assert admin(legacy)["body"] == original

    journal_text = admin(daily)["body"]
    journal = run_fact_analysis(app, admin, daily, fact_reply(journal_text, replacement, url))
    assert journal["fact_checks"] == 1 and journal["note_drafts"] == 1 and not journal.get("revision_pending")
    assert admin(daily)["body"] == journal_text


def approve(api, card, expected=200):
    return api(f"/ai/review/{card['id']}", "POST", {"action": "approve", "revision": card["revision"]},
               expected=expected)


def test_organization(app, admin, reader, daily):
    target, _ = new_note(admin, "knowledge", title="月相原理", body="月球反射阳光。", folder="自然科学/天文")
    existing, _ = new_note(admin, "knowledge", title="观星时间", body="记录月相和观测日期。", folder="自然科学")
    outsider, _ = new_note(reader, "knowledge", title="另一个空间的笔记", body="月相。")
    target_id, existing_id, outsider_id = (path.split("/")[-1] for path in (target, existing, outsider))
    replacement = "月相随日地月相对位置变化。"
    original = "原记录中对月相的解释。"
    markup = f"\n\n![观察图](/api/notes/example/images/diagram.png)\n\n见[观星时间]({existing})。"
    for revise in (False, True):
        source, version = new_note(admin, "knowledge", title="月相观察", body=original + markup,
                                   tags=["观察"], favorite=True)
        note_id = source.split("/")[-1]
        answer = fact_reply(original, replacement, "https://example.com/facts")["answer"]
        answer.update(knowledge=[], organization={"folder": "自然科学/天文", "reason": "正文是月相与天文观测。",
                                                   "link_summary": "月相原理解释了这篇笔记中的观测。"},
                      links=[{"target_id": key, "reason": "补充月相观测的原理。"}
                             for key in (target_id, target_id, existing_id, outsider_id, note_id)])
        options = None
        if revise:
            answer["revision"] = {"title": "月相观察", "body": replacement + markup, "reason": "修订原理。",
                                  "source_urls": []}
            options = {"mode": "revise", "instruction": "改写第一段", "research": False}
        result = run_fact_analysis(app, admin, source, {"answer": answer}, options)
        assert result["organization"]["folder"] == "自然科学/天文"
        assert result["organization"]["links"] == 2 and result["organization"]["existing_links"] >= 1
        job_id = admin("/ai/jobs?note=" + note_id)["jobs"][0]["id"]
        review = "/ai/review?note=" + note_id + "&job=" + job_id
        cards = {item["kind"]: item for item in admin(review)["suggestions"]}
        folder, revision = (cards[kind] for kind in ("folder", "revision"))
        proposed = [item for item in admin(review)["suggestions"] if item["kind"] == "link"]
        link = next(item for item in proposed if not item["cross_user"])
        cross_link = next(item for item in proposed if item["cross_user"])
        assert admin(source)["note"]["folder"] == "" and admin(source)["body"] == original + markup
        assert not reader(review)["suggestions"]
        assert not reader("/household-requests")["requests"]
        approve(reader, folder, expected=404)
        approve(reader, link, expected=404)
        graph = admin("/graph")
        edge = {"source": note_id, "target": target_id}
        assert edge not in graph["links"]
        assert any(row["source"] == note_id and row["target"] == target_id for row in graph["suggested"])
        assert link["payload"]["target_id"] == target_id
        assert cross_link["payload"]["target_id"] == outsider_id
        changed_folder = "天文资料/月相" if revise else folder["payload"]["folder"]
        if revise:
            edited = admin(f"/ai/review/{folder['id']}", "POST",
                           {"action": "edit", "revision": folder["revision"], "folder": changed_folder})
            folder["revision"] = edited["revision"]
        if revise:
            approve(admin, revision)
            assert admin(source)["note"]["folder"] == ""
            assert admin(source)["body"] == replacement + markup
            assert not any(item["stale"] for item in admin(review)["suggestions"])
            approve(admin, folder)
        else:
            approve(admin, folder)
            assert admin(source)["body"] == original + markup
            assert not any(item["stale"] for item in admin(review)["suggestions"])
            approve(admin, revision)
        published = approve(admin, link)
        assert approve(admin, link) == published
        sent = approve(admin, cross_link)
        assert sent["household_status"] == "pending"
        assert approve(admin, cross_link) == sent
        cross_edge = {"source": note_id, "target": outsider_id}
        assert cross_edge not in admin("/graph?family=1")["links"]
        pending = reader("/household-requests")["requests"][0]
        assert pending["source"] == note_id and pending["target"] == outsider_id
        endpoint = "/household-requests/" + pending["id"]
        admin(endpoint, "POST", {"action": "approve"}, expected=403)
        if revise:
            reader(endpoint, "POST", {"action": "reject"})
            assert cross_edge not in admin("/graph?family=1")["links"]
        else:
            reader(endpoint, "POST", {"action": "approve"})
            assert cross_edge in admin("/graph?family=1")["links"]
            assert note_id in {entry["id"] for entry in reader(outsider)["incoming"]}
        saved = reader(source)
        assert saved["note"]["version"] == version + 2 and saved["note"]["folder"] == changed_folder
        assert saved["note"]["status"] == "active" and saved["note"]["favorite"] and saved["note"]["tags"] == ["观察"]
        assert saved["body"] == replacement + markup
        assert {entry["id"] for entry in saved["outgoing"]} == (
            {target_id, existing_id} if revise else {target_id, existing_id, outsider_id}
        )
        assert note_id in {entry["id"] for entry in reader(target)["incoming"]}
        assert admin("/graph")["links"].count(edge) == 1
        assert all(item["kind"] == "correction" and item["stale"] for item in admin(review)["suggestions"])

    stale, version = new_note(admin, "knowledge", title="待手动修改", body=original)
    result = run_fact_analysis(app, admin, stale, {"answer": answer})
    assert result["organization"]["links"] >= 1
    stale_cards = admin("/ai/review?note=" + stale.split("/")[-1])["suggestions"]
    admin(stale, "PATCH", {"version": version, "body": "作者修改过正文。"})
    for card in stale_cards:
        approve(admin, card, expected=409)

    result, proposals = ai.organization_proposals(answer, {"kind": "knowledge", "title": "测试"}, [])
    assert result["candidates"] == 0 and result["links"] == 0 and [kind for kind, _ in proposals] == ["folder"]
    result, proposals = ai.organization_proposals(answer, {"kind": "daily", "title": "Journal"}, [])
    assert result["folder_mode"] == "journal" and not proposals and admin(daily)["note"]["folder"] == ""


def test_usage_count_without_cap(app, admin, reader):
    note, version = new_note(admin, "knowledge", title="调用统计回归", body="用于检查队列和计数。")
    note_id = note.rsplit("/", 1)[-1]
    initial = admin("/ai/status")["monthly"]
    with app.app_context(), storage.connect() as db:
        db.execute(
            """INSERT INTO ai_jobs (id, owner, note_id, note_version, kind, digest, status, started_at)
               SELECT gen_random_uuid(), n.owner, n.id, %s, 'analysis', 'usage-fixture', 'completed',
                      CASE WHEN fixture <= 61 THEN now() ELSE %s::timestamptz - interval '1 second' END
               FROM notes n CROSS JOIN generate_series(1, 62) AS fixture
               WHERE n.id = %s""",
            (version, ai.month_start(), note_id),
        )
    reported = admin("/ai/status")["monthly"]
    assert set(reported) == {"calls", "input_tokens", "output_tokens"}
    assert reported == {**initial, "calls": initial["calls"] + 61}
    assert reader("/ai/status")["monthly"] == reported

    jobs = [admin("/ai" + note + "/jobs", "POST", {"question": f"说明第 {number} 个例子。", "research": False},
                  expected=202)["id"] for number in range(1, 14)]
    assert admin("/ai/status")["monthly"] == reported
    result = {"answer": {"summary": "测试答复。"}, "usage": {"input_tokens": 2, "output_tokens": 3}}
    with app.app_context(), storage.connect() as db, patch.object(ai_provider, "run_openai", return_value=result) as provider:
        job = ai.take(db, codex_ready=False)
        assert str(job["id"]) == jobs[0]
        ai.process(db, job)
        provider.assert_called_once()
    task = next(row for row in admin("/ai/jobs?note=" + note_id)["jobs"] if row["id"] == jobs[0])
    assert task["status"] == "completed"
    after = admin("/ai/status")["monthly"]
    assert after["calls"] == reported["calls"] + 1
    assert int(after["input_tokens"]) == int(reported["input_tokens"]) + 2
    assert int(after["output_tokens"]) == int(reported["output_tokens"]) + 3


def test_codex_model_snapshot(app, admin, reader):
    with app.app_context(), storage.connect() as db, patch.object(ai_provider, "codex_configured", return_value=True):
        current = admin("/ai/providers")
        ai.runtime(db, "ready", {"model": "catalog-model-one", "reasoning_effort": "high"})
        config = admin("/ai/providers", "PATCH", {"provider": "codex"})
        assert config["provider"] == "codex"
        for field in ("model", "base_url", "protocol", "has_key"):
            assert config[field] == current[field]
        assert config["codex"] == {"state": "ready", "model": "catalog-model-one", "reasoning_effort": "high"}
        ai.runtime(db, "ready", {"model": "catalog-model-two", "reasoning_effort": "high"})
        assert admin("/ai/providers")["codex"]["model"] == "catalog-model-two"
        reader("/ai/providers", expected=403)
        db.execute("UPDATE ai_runtime SET updated_at = now() - interval '7 minutes'")
        assert admin("/ai/providers")["codex"] == {
            "state": "unavailable", "model": None, "reasoning_effort": None,
        }


def run():
    app = create_app()
    admin = signed_in(app, "admin", os.environ["APP_PASSWORD"])
    password = uuid4().hex
    username = "reader-" + uuid4().hex[:10]
    admin("/members", "POST", {"username": username, "password": password}, expected=201)
    reader = signed_in(app, username, password)
    assert not reader("/session")["user"]["ai_openai_auto"]
    reader("/ai/providers", expected=403)
    reader("/ai/providers", "PATCH", {}, expected=403)
    config = {"provider": "openai", "model": "gpt-5-mini"}
    admin("/ai/providers", "PATCH", config, expected=400)
    fake_key = "synthetic-test-key-" + uuid4().hex
    settings = admin("/ai/providers", "PATCH", {**config, "api_key": fake_key})
    assert settings["has_key"] and fake_key not in str(settings)
    assert admin("/ai/providers") == settings

    source, base_version = new_note(admin, "knowledge", title="待补全", folder="公开知识", tags=["例子"], favorite=True)
    daily, _ = new_note(admin, "daily", body="应保持原样的随手记")
    assert not admin("/ai/jobs")["jobs"]
    payload = {"mode": "revise", "instruction": "查阅公开来源后补全定义和示例。", "research": True}
    admin("/ai" + source + "/jobs", "POST", {**payload, "instruction": ""}, expected=400)
    admin("/ai" + daily + "/jobs", "POST", payload, expected=400)
    reader("/ai" + source + "/jobs", "POST", payload, expected=404)

    reader("/settings", "PATCH", {"ai_openai_auto": True})
    reader_note, _ = new_note(reader, "knowledge", title="成员自动分析", body="正文用于排队验证。")
    assert reader("/ai/jobs")["jobs"][0]["provider"] == "openai"
    assert not admin("/ai/jobs")["jobs"]
    reader("/settings", "PATCH", {"ai_openai_auto": False})
    assert reader("/ai/jobs")["jobs"][0]["status"] == "cancelled"
    assert reader(reader_note)["body"] == "正文用于排队验证。"

    for instruction in (payload["instruction"], "补全条目并检查定义。"):
        admin("/ai" + source + "/jobs", "POST", {**payload, "instruction": instruction}, expected=202)

    # Switching back preserves the OpenAI key and the provider already recorded on queued jobs.
    assert admin("/ai/providers", "PATCH", {**config, "provider": "codex"})["has_key"]
    assert admin("/ai/providers", "PATCH", config)["has_key"]
    url = "https://example.com/definitions"
    excerpt = "An original quotation from a public educational source."
    connection = MagicMock()
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.read.return_value = json.dumps(model_reply(url, excerpt)).encode()
    with app.app_context(), storage.connect() as db, patch.object(ai_provider, "OpenAIConnection", return_value=connection), \
            patch.object(ai_evidence, "read_public_page", side_effect=[
                (ai_evidence.normalized(excerpt), url), ("The published text did not match.", url),
            ]):
        stored = ai_provider.settings(db)["encrypted_key"]
        assert fake_key.encode() not in stored
        for _ in range(2):
            job = ai.take(db, codex_ready=False)
            assert job["provider"] == "openai"
            ai.process(db, job)
    request = connection.request.call_args
    assert request.args == ("POST", "/v1/responses")
    assert request.kwargs["headers"]["Authorization"] == "Bearer " + fake_key
    body = json.loads(request.kwargs["body"])
    assert body["tool_choice"] == "required" and body["tools"] == [{"type": "web_search"}]
    assert body["store"] is False and body["text"]["format"]["strict"] is True
    assert '"task": "revise"' in body["input"] and "补全条目并检查定义。" in body["input"]

    assert admin(source)["body"] == ""
    reviews = admin("/ai/review?kind=revision")["suggestions"]
    assert len(reviews) == 2 and not reader("/ai/review?kind=revision")["suggestions"]
    first, second = reviews
    edit_path = f"/ai/review/{first['id']}"
    assert first["payload"]["citation_gap"] and not first["payload"]["evidence"]
    assert first["payload"]["unchecked_urls"] == [url]
    assert not second["payload"]["citation_gap"] and second["payload"]["evidence"][0]["url"] == url
    reader(edit_path, "POST", {"action": "approve", "revision": first["revision"]}, expected=404)
    final = first["payload"]["body"] + "\n人工补充。"
    updated = admin(edit_path, "POST", {"action": "edit", "revision": first["revision"], "title": "审核稿", "body": final})
    approval = {"action": "approve", "revision": updated["revision"]}
    assert admin(edit_path, "POST", approval)["note_id"] == source.split("/")[-1]
    admin(edit_path, "POST", approval)
    approved = admin("/ai/review?kind=revision&status=approved")["suggestions"][0]
    assert approved["id"] == first["id"] and approved["payload"]["citation_gap"]
    assert approved["payload"]["unchecked_urls"] == [url] and not approved["payload"]["evidence"]
    note = reader(source)
    assert not note["editable"] and note["body"] == final
    assert (note["note"]["version"], note["note"]["folder"], note["note"]["tags"], note["note"]["favorite"]) == (
        base_version + 1, "公开知识", ["例子"], True)
    assert admin(source + f"/versions/{base_version}")["body"] == ""
    admin(f"/ai/review/{second['id']}", "POST", {"action": "approve", "revision": second["revision"]}, expected=409)
    assert admin(daily)["body"] == "应保持原样的随手记"
    admin("/ai/providers", "PATCH", {**config, "base_url": "https://example.com/v1"}, expected=400)
    assert admin("/ai/providers")["has_key"]
    test_chat(app, admin, source)
    test_fact_workflow(app, admin, reader, daily)
    test_organization(app, admin, reader, daily)
    test_usage_count_without_cap(app, admin, reader)
    test_codex_model_snapshot(app, admin, reader)
    admin("/ai/providers", "PATCH", {**config, "provider": "codex", "clear_key": True})
    assert not admin("/ai/providers")["has_key"]
    print("Verified provider requests, dynamic Codex status, usage accounting and note review.")


if __name__ == "__main__":
    run()
