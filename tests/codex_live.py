"""Exercise the real provider using public astronomy facts in a disposable deployment."""
import argparse
import os
import time
from urllib.parse import urlencode
from uuid import uuid4

from http_smoke import Client


def wait_for(client, note_id, job_id):
    until = time.monotonic() + 230
    previous = None
    while time.monotonic() < until:
        tasks = client.api("/ai/jobs?" + urlencode({"note": note_id}))["jobs"]
        task = next(row for row in tasks if row["id"] == job_id)
        if task["status"] != previous:
            print(task["kind"], task["status"], flush=True)
            previous = task["status"]
        if task["status"] not in ("running", "queued"):
            assert task["status"] == "completed", task.get("error")
            return task
        time.sleep(3)
    raise AssertionError("Codex job did not complete")


def make_note(client, kind, title, body):
    identifier = str(uuid4())
    client.api("/notes", "POST", {"id": identifier, "kind": kind}, expected=201)
    client.api("/notes/" + identifier, "PATCH", {"version": 1, "title": title, "body": body})
    return identifier


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("--question", action="store_true")
    args = parser.parse_args()
    client = Client(args.base)
    client.login("admin", os.environ["SMOKE_APP_PASSWORD"])
    assert client.api("/ai/status")["state"] == "ready"
    client.api("/settings", "PATCH", {"ai_auto": False})
    target = make_note(client, "knowledge", "冥王星与矮行星",
                       "冥王星曾被认为是第九颗行星。研究行星和矮行星的分类标准可以帮助理解这一变化。")
    client.api("/settings", "PATCH", {"ai_auto": True})
    original = "太阳系有九颗行星。NASA 官网是如何说明太阳系行星数量和冥王星分类的？我想整理成可复习的笔记。"
    source = make_note(client, "article", "太阳系行星与矮行星学习记录", original)
    queued = client.api("/ai/jobs?" + urlencode({"note": source}))["jobs"]
    assert len(queued) == 1 and queued[0]["status"] in ("queued", "running", "completed"), queued
    activated = client.api(f"/ai/notes/{source}/jobs", "POST", {}, expected=202)
    assert activated["id"] == queued[0]["id"]
    result = wait_for(client, source, activated["id"])
    assert result["usage"]["input_tokens"] > 0
    evidence = result["result"]["sources"]
    assert result["result"].get("opened") or evidence
    print("Verified sources:", [item["title"] for item in evidence], flush=True)
    assert evidence
    reviews = client.api("/ai/review?" + urlencode({"note": source}))["suggestions"]
    print("Review types:", [(item["kind"], item["payload"].get("citation_gap", False)) for item in reviews], flush=True)
    knowledge = next(item for item in reviews if item["kind"] == "knowledge" and not item["payload"]["citation_gap"])
    correction = next(item for item in reviews if item["kind"] == "correction" and not item["payload"]["citation_gap"])
    relationship = next(item for item in reviews if item["kind"] == "link" and item["payload"]["target_id"] == target)
    prior = client.api("/graph")
    assert all(node["id"] != knowledge["id"] for node in prior["nodes"])
    for item in (knowledge, correction, relationship):
        choice = {"action": "approve", "revision": item["revision"]}
        first = client.api(f"/ai/review/{item['id']}", "POST", choice)
        assert client.api(f"/ai/review/{item['id']}", "POST", choice) == first
    graph = client.api("/graph")
    assert {"source": knowledge["id"], "target": source} in graph["links"]
    assert {"source": source, "target": target} in graph["links"]
    note = client.api(f"/notes/{source}")
    assert note["body"] == original and note["annotations"][0]["payload"]["evidence"]
    print("Verified original note unchanged, plus approved annotation, knowledge note and graph edges.", flush=True)

    if args.question:
        followup = client.api(f"/ai/notes/{source}/jobs", "POST",
                              {"question": "用一句话解释为什么冥王星属于矮行星。"}, expected=202)
        output = wait_for(client, source, followup["id"])
        assert "冥王星" in output["result"]["summary"]
        print("Follow-up completed.", flush=True)


if __name__ == "__main__":
    main()
