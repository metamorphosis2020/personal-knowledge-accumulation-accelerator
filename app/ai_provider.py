import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
from base64 import urlsafe_b64encode
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken
from flask import abort, current_app

SCHEMAS = Path(__file__).resolve().parents[1] / "integrations" / "codex"
OPENAI_ERRORS = {
    "auth": "OpenAI 兼容 API Key 无效或项目没有权限，请检查设置。",
    "quota": "OpenAI 兼容 API 额度不足或请求达到速率限制。",
    "configuration": "OpenAI 兼容 API 配置已变更或模型不支持此任务，请检查设置后重试。",
    "unavailable": "服务器暂时无法连接 OpenAI 兼容 API。",
    "timeout": "OpenAI 兼容 API 请求超时，本次调用可能已提交。",
    "provider": "OpenAI 兼容 API 未完成请求，可以手动重试。",
    "output": "OpenAI 兼容 API 未返回完整的结构化结果。",
}


class ProviderError(Exception):
    pass


def codex_configured():
    return os.environ.get("AI_PROVIDER") == "codex"


def settings(connection, *, lock=False):
    query = """SELECT active, model, base_url, protocol, web_search, json_mode, encrypted_key, version
               FROM ai_provider_settings WHERE id"""
    return connection.execute(query + (" FOR UPDATE" if lock else "")).fetchone()


def public(config):
    return {"provider": config["active"], "has_key": config["encrypted_key"] is not None,
            "codex_configured": codex_configured(),
            **{field: config[field] for field in ("model", "base_url", "protocol", "web_search", "json_mode")}}


def ready(config):
    if config["active"] == "codex":
        return codex_configured()
    return config["encrypted_key"] is not None or urlsplit(config["base_url"]).scheme == "http"


def can_research(config):
    return config["active"] == "codex" or (config["protocol"] == "responses" and config["web_search"])


def local_host(host):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith((".localhost", ".internal", ".local"))
    return (ip.is_loopback or ip.is_private) and not (ip.is_unspecified or ip.is_link_local)


def normalize_url(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[!-~]{1,380}", raw):
        raise ValueError
    url = urlsplit(raw)
    host = url.hostname
    if (url.scheme not in ("http", "https") or not host or url.username is not None or url.password is not None
            or url.fragment or url.query or "?" in raw or "#" in raw or "\\" in raw
            or not re.fullmatch(r"/?[a-zA-Z0-9_.~/-]*", url.path)
            or any(part in (".", "..") for part in url.path.split("/"))
            or not re.fullmatch(r"[a-zA-Z0-9.:-]+", host) or url.port == 0):
        raise ValueError
    if url.scheme == "http" and not local_host(host):
        raise ValueError
    return urlunsplit((url.scheme, url.netloc.lower(), url.path.rstrip("/"), "", ""))


def key_cipher():
    key = current_app.secret_key.encode("utf-8")
    derived = hmac.digest(key, "personal-knowledge-system/openai-key/v1".encode(), hashlib.sha256)
    return Fernet(urlsafe_b64encode(derived))


def update(connection, data):
    active = data.get("provider")
    key = data.get("api_key", "")
    if active not in ("codex", "openai"):
        abort(400, "请选择有效的 AI 提供者")
    if not isinstance(key, str) or (key and not re.fullmatch(r"[!-~]{1,512}", key)):
        abort(400, "请输入有效的 API Key，去掉两端空格")
    for field in ("clear_key", "web_search", "json_mode"):
        if field in data and type(data[field]) is not bool:
            abort(400, "AI 提供者设置无效")
    clear = data.get("clear_key", False)
    if clear and key:
        abort(400, "请在替换和清除 Key 中选择一项")
    with connection.transaction():
        current = settings(connection, lock=True)
        model = data.get("model", current["model"])
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9@][a-zA-Z0-9._:/@-]{0,199}", model):
            abort(400, "请输入有效的模型 ID")
        try:
            base_url = normalize_url(data.get("base_url", current["base_url"]))
        except ValueError:
            abort(400, "请输入有效的 API Base URL。公网使用 HTTPS，内网服务可使用 HTTP。")
        protocol = data.get("protocol", current["protocol"])
        if protocol not in ("responses", "chat"):
            abort(400, "请选择有效的 API 接口格式")
        web_search = protocol == "responses" and data.get("web_search", current["web_search"])
        values = {"active": active, "model": model, "base_url": base_url, "protocol": protocol,
                  "web_search": web_search, "json_mode": data.get("json_mode", current["json_mode"])}
        encrypted = current["encrypted_key"] if base_url == current["base_url"] else None
        if key:
            encrypted = key_cipher().encrypt(key.encode("ascii"))
        elif clear:
            encrypted = None
        values["encrypted_key"] = encrypted
        if active == "openai" and not ready(values):
            abort(400, "使用 HTTPS 兼容接口前请填写此地址的 API Key")
        values["bump"] = int(any(values[field] != current[field] for field in values if field != "active"))
        connection.execute(
            """UPDATE ai_provider_settings SET active = %(active)s, model = %(model)s, encrypted_key = %(encrypted_key)s,
                      base_url = %(base_url)s, protocol = %(protocol)s, web_search = %(web_search)s, json_mode = %(json_mode)s,
                      version = version + %(bump)s WHERE id""",
            values,
        )
    return public(values)


class OpenAIConnection(HTTPSConnection):
    def connect(self):
        path = os.environ.get("OPENAI_TUNNEL_SOCKET")
        if not path or local_host(self.host) or self.port != 443 or ":" in self.host:
            return super().connect()
        with socket.socket(socket.AF_UNIX) as relay:
            relay.settimeout(self.timeout)
            relay.connect(path)
            relay.sendall(json.dumps({"op": "openai_tunnel", "host": self.host}).encode("ascii") + b"\n")
            if relay.recv(1) != b"+":
                raise OSError("OpenAI relay unavailable")
            self.sock = self._context.wrap_socket(relay, server_hostname=self.host)


def request_response(config, payload, key):
    base = urlsplit(config["base_url"])
    connector = OpenAIConnection if base.scheme == "https" else HTTPConnection
    connection = connector(base.hostname, port=base.port, timeout=130)
    endpoint = "/responses" if config["protocol"] == "responses" else "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        connection.request("POST", base.path + endpoint, body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                           headers=headers)
        with connection.getresponse() as response:
            code = response.status
            body = response.read(1024 * 1024 + 1) if code == 200 else b""
    except (OSError, HTTPException) as error:
        raise ProviderError("timeout" if isinstance(error, TimeoutError) else "unavailable") from None
    finally:
        connection.close()
    if code in (401, 403):
        raise ProviderError("auth")
    if code == 429:
        raise ProviderError("quota")
    if code in (400, 404):
        raise ProviderError("configuration")
    if code != 200:
        raise ProviderError("provider")
    if len(body) > 1024 * 1024:
        raise ProviderError("output")
    try:
        return json.loads(body)
    except ValueError:
        raise ProviderError("output") from None


def run_openai(config, key, prompt, *, research, mode):
    filename = "graph.json" if mode == "graph" else "response.json"
    schema = json.loads((SCHEMAS / filename).read_text(encoding="utf-8"))
    if config["protocol"] == "chat":
        return run_chat(config, key, prompt, schema)
    payload = {
        "model": config["model"], "input": prompt, "store": False, "max_output_tokens": 16000,
        "text": {"format": {"type": "json_schema", "name": "knowledge_" + mode, "strict": True, "schema": schema}},
    }
    if research:
        payload["tools"] = [{"type": "web_search"}]
        payload["include"] = ["web_search_call.action.sources"]
        if mode == "revision":
            payload["tool_choice"] = "required"
    response = request_response(config, payload, key)
    if not isinstance(response, dict) or response.get("status") != "completed":
        raise ProviderError("output")
    opened = {}
    searches = 0
    output = []

    def record(item):
        url = item.get("url")
        if isinstance(url, str) and len(url) <= 2048 and len(opened) < 48:
            opened[url] = str(item.get("title") or "")[:220]

    for item in response.get("output", []):
        if item.get("type") == "web_search_call" and item.get("status") == "completed":
            action = item.get("action") or {}
            if action.get("type") == "search":
                searches += 1
            elif action.get("type") in ("open_page", "find"):
                record(action)
            for source in action.get("sources") or []:
                record(source)
        if item.get("type") == "message":
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    output.append(part["text"])
                    for annotation in part.get("annotations") or []:
                        if annotation.get("type") == "url_citation":
                            record(annotation)
    try:
        answer = json.loads("".join(output))
    except ValueError:
        raise ProviderError("output") from None
    usage = response.get("usage") or {}
    return {"answer": answer, "usage": {field: usage[field] for field in ("input_tokens", "output_tokens")
                                      if type(usage.get(field)) is int and 0 <= usage[field] < 10_000_000},
            "opened": opened, "searches": searches}


def run_chat(config, key, prompt, schema):
    instructions = ("你的回复必须是一个符合以下 JSON Schema 的 JSON 对象。返回完整的 JSON 正文。"
                    "不要输出 Markdown 围栏、说明文字或推理过程。\n")
    payload = {
        "model": config["model"],
        "messages": [{"role": "system", "content": instructions + json.dumps(schema, ensure_ascii=False)},
                     {"role": "user", "content": prompt}],
    }
    if config["json_mode"]:
        payload["response_format"] = {"type": "json_object"}
    response = request_response(config, payload, key)
    try:
        choice = response["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ProviderError("output")
        content = choice["message"]["content"].strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.I | re.S)
        answer = json.loads(fenced[1] if fenced else content)
        usage = response.get("usage") or {}
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise ProviderError("output") from None
    token_fields = {"input_tokens": "prompt_tokens", "output_tokens": "completion_tokens"}
    return {"answer": answer, "usage": {key_name: usage[field] for key_name, field in token_fields.items()
                                      if type(usage.get(field)) is int and 0 <= usage[field] < 10_000_000},
            "opened": {}, "searches": 0}


def openai_credentials(connection, job):
    config = settings(connection)
    if config["version"] != job["provider_version"] or not ready({**config, "active": "openai"}):
        raise ProviderError("configuration")
    try:
        encrypted = config["encrypted_key"]
        return config, key_cipher().decrypt(encrypted).decode("ascii") if encrypted else None
    except InvalidToken:
        raise ProviderError("configuration") from None
