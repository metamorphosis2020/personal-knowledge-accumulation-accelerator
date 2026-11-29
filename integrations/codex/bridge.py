"""Run a restricted Codex CLI on the host, accessible from the worker over Unix sockets."""
import json
import logging
import os
import re
import select
import shutil
import socket
import socketserver
import struct
import subprocess
import tempfile
import threading
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.request import getproxies

SCHEMAS = {
    "notes": Path(__file__).with_name("response.json").resolve(),
    "graph": Path(__file__).with_name("graph.json").resolve(),
}
MAX_REQUEST = 128 * 1024
MAX_RESULT = 256 * 1024
RUN_TIMEOUT = 300
TUNNEL_TIMEOUT = 150
REASONING_EFFORT = "high"
MODEL_REFRESH_SECONDS = 60
MODEL_ID = re.compile(r"[a-z0-9_.-]{1,80}")
COMMAND = shutil.which("codex")
FEATURES = ("shell_tool", "view_image", "apps", "plugins", "computer_use", "browser_use",
            "in_app_browser", "browser_use_external", "multi_agent", "multi_agent_v2",
            "remote_control", "hooks", "skill_mcp_dependency_install", "workspace_dependencies",
            "shell_snapshot", "daemon_auto_start")
LOGIN_ENV = {key: value for key, value in os.environ.items()
             if key not in {"OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"}}
AUTH_LOCK = threading.Lock()
LAST_AUTH = (None, 0)
DEFAULT_MODEL = None


class BridgeError(Exception):
    pass


def authenticated(refresh=False):
    global LAST_AUTH
    with AUTH_LOCK:
        value, expiry = LAST_AUTH
        if not refresh and expiry > monotonic():
            return value
        try:
            check = subprocess.run([COMMAND, "login", "status"], env=LOGIN_ENV, capture_output=True, timeout=5)
            output = check.stdout + check.stderr
            valid = check.returncode == 0 and b"Logged in using ChatGPT" in output
        except (OSError, TypeError, subprocess.TimeoutExpired):
            valid = False
        LAST_AUTH = (valid, monotonic() + 30)
        return valid


def selected_model():
    override = LOGIN_ENV.get("PK_CODEX_MODEL")
    if override and not MODEL_ID.fullmatch(override):
        raise BridgeError("configuration")
    return override or DEFAULT_MODEL


def catalog_default():
    """Read Codex's live default using app-server metadata, without opening a turn."""
    with tempfile.TemporaryDirectory(prefix="pk-codex-catalog-") as directory:
        arguments = [COMMAND, "app-server", "--stdio", "-c", 'forced_login_method="chatgpt"']
        for feature in FEATURES:
            arguments.extend(("--disable", feature))
        process = subprocess.Popen(arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   cwd=directory, env=LOGIN_ENV)
        pending = b""
        deadline = monotonic() + 10

        def send(message):
            process.stdin.write(json.dumps(message).encode() + b"\n")
            process.stdin.flush()

        def request(identifier, method, params):
            nonlocal pending
            send({"id": identifier, "method": method, "params": params})
            while True:
                newline = pending.find(b"\n")
                if newline != -1:
                    line, pending = pending[:newline], pending[newline + 1:]
                    response = json.loads(line)
                    if response.get("id") == identifier:
                        return response["result"]
                    continue
                remaining = deadline - monotonic()
                if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                    raise TimeoutError
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise EOFError
                pending += chunk
                if len(pending) > 512 * 1024:
                    raise ValueError("Model catalog response exceeds the buffer")

        try:
            request(1, "initialize", {"clientInfo": {
                "name": "personal-knowledge-system", "title": "Personal Knowledge", "version": "1.0",
            }})
            send({"method": "initialized", "params": {}})
            catalog = request(2, "model/list", {"modelProvider": "openai", "includeHidden": False})
            for entry in catalog["data"]:
                model = entry.get("model")
                if entry.get("isDefault") and isinstance(model, str) and MODEL_ID.fullmatch(model):
                    return model
        finally:
            process.stdin.close()
            process.stdout.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    return None


def refresh_default_model():
    global DEFAULT_MODEL
    while True:
        try:
            if authenticated():
                model = catalog_default()
                if model:
                    DEFAULT_MODEL = model
        except (OSError, ValueError, TypeError, KeyError, EOFError, AttributeError):
            pass
        sleep(MODEL_REFRESH_SECONDS)


def run(prompt, research, mode):
    if not authenticated():
        raise BridgeError("auth")
    with tempfile.TemporaryDirectory(prefix="pk-codex-") as name:
        directory = Path(name)
        output = directory / "result.json"
        events = directory / "events.jsonl"
        arguments = [
            COMMAND, "-a", "never", "exec", "--cd", name, "--skip-git-repo-check", "--ephemeral",
            "--ignore-user-config", "--ignore-rules", "--sandbox", "read-only", "--color", "never",
            "-c", 'forced_login_method="chatgpt"', "-c", f'model_reasoning_effort="{REASONING_EFFORT}"',
            "-c", f'web_search="{ "live" if research else "disabled" }"',
            "--json", "--output-schema", str(SCHEMAS[mode]), "-o", str(output),
        ]
        for feature in FEATURES:
            arguments.extend(("--disable", feature))
        model = selected_model()
        if model:
            arguments.extend(("--model", model))
        arguments.append("-")
        try:
            with events.open("wb") as stream:
                process = subprocess.run(
                    arguments, input=prompt.encode(), stdout=stream, stderr=subprocess.DEVNULL,
                    env=LOGIN_ENV, cwd=directory, timeout=RUN_TIMEOUT,
                )
        except subprocess.TimeoutExpired as error:
            raise BridgeError("timeout") from error
        except OSError as error:
            raise BridgeError("unavailable") from error
        usage, opened, searches, last_error = trace(events)
        if process.returncode or not output.is_file():
            if re.search(r"quota|usage limit|rate limit|too many requests|\b429\b", last_error, re.I):
                raise BridgeError("quota")
            if re.search(r"unauthorized|unauthenticated|\b401\b|token.*expired", last_error, re.I):
                authenticated(refresh=True)
                raise BridgeError("auth")
            raise BridgeError("provider")
        if output.stat().st_size > MAX_RESULT:
            raise BridgeError("output")
        try:
            answer = json.loads(output.read_bytes())
        except (UnicodeError, ValueError) as error:
            raise BridgeError("output") from error
        return {"answer": answer, "usage": usage, "opened": opened, "searches": searches}


def trace(path):
    usage = {}
    opened = {}
    searches = 0
    last_error = ""
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind in {"turn.failed", "error"}:
                last_error += str(event.get("error") or event.get("message"))[:400]
                last_error = last_error[-1000:]
            if kind == "turn.completed":
                usage = {key: value for key, value in event.get("usage", {}).items()
                         if type(value) is int and 0 <= value < 10_000_000}
            item = event.get("item", {})
            if kind != "item.completed" or item.get("type") != "web_search":
                continue
            action = item.get("action") or {}
            if action.get("type") == "search":
                searches += 1
            for result in item.get("results", []):
                if not re.fullmatch(r"turn\d+view\d+", result.get("ref_id", "")):
                    continue
                url = result.get("url", "")
                if isinstance(url, str) and len(url) <= 2048 and len(opened) < 16:
                    opened[url] = str(result.get("title") or "")[:220]
    return usage, opened, searches, last_error


def openai_tunnel(client, host):
    # The worker establishes end-to-end TLS. Only the application user can request relays.
    if not isinstance(host, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host):
        return
    proxy = urlsplit(getproxies().get("https", ""))
    if proxy.scheme != "http" or not proxy.hostname or proxy.username or proxy.password:
        return
    with_proxy = HTTPConnection(proxy.hostname, proxy.port or 80, timeout=8)
    try:
        with_proxy.set_tunnel(host, 443)
        with_proxy.connect()
        upstream = with_proxy.sock
        client.settimeout(TUNNEL_TIMEOUT)
        upstream.settimeout(TUNNEL_TIMEOUT)
        client.sendall(b"+")
        targets = {client: upstream, upstream: client}
        while True:
            readable, _, _ = select.select(targets, [], [], TUNNEL_TIMEOUT)
            if not readable:
                return
            for source in readable:
                chunk = source.recv(65536)
                if not chunk:
                    return
                targets[source].sendall(chunk)
    except (OSError, HTTPException):
        return
    finally:
        with_proxy.close()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(8)
        credentials = self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _, peer_uid, _ = struct.unpack("3i", credentials)
        if peer_uid not in {os.getuid(), 10001}:
            return
        try:
            line = self.rfile.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST:
                return
            data = json.loads(line)
            if data["op"] == "openai_tunnel":
                openai_tunnel(self.connection, data.get("host", "api.openai.com"))
                return
            if data["op"] == "ping":
                response = {"ok": authenticated(), "busy": self.server.work.locked(),
                            "model": selected_model(), "reasoning_effort": REASONING_EFFORT}
            elif (data["op"] == "run" and isinstance(data.get("prompt"), str)
                  and type(data.get("research")) is bool
                  and data.get("mode", "notes") in SCHEMAS):
                if not self.server.work.acquire(blocking=False):
                    response = {"error": "busy"}
                else:
                    try:
                        response = run(data["prompt"], data["research"], data.get("mode", "notes"))
                    finally:
                        self.server.work.release()
            else:
                return
        except (BridgeError, OSError) as error:
            response = {"error": str(error) if isinstance(error, BridgeError) else "unavailable"}
        except (ValueError, KeyError, TypeError):
            response = {"error": "request"}
        try:
            self.wfile.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
        except OSError:
            pass


class Bridge(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def handle_error(self, request, client_address):
        logging.error("A Codex bridge request failed")


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True, type=Path)
    options = parser.parse_args()
    directory = options.directory
    directory.mkdir(mode=0o750, exist_ok=True)
    directory.chmod(0o750)
    path = directory / "bridge.sock"
    if path.exists():
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise SystemExit("A Codex bridge is already running")
    os.umask(0o077)
    with Bridge(str(path), Handler) as server:
        server.work = threading.Lock()
        path.chmod(0o660)
        if not LOGIN_ENV.get("PK_CODEX_MODEL"):
            threading.Thread(target=refresh_default_model, daemon=True).start()
        logging.warning("Codex bridge ready")
        server.serve_forever()


if __name__ == "__main__":
    main()
