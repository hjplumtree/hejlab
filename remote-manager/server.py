#!/usr/bin/env python3
"""Local connections and read-only device operations."""
import argparse
from copy import deepcopy
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shlex
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import quote
from uuid import uuid4

from keychain import Keychain, KeychainError
from operations import (
    MODEL, OperationError, api_request, available_summary_models, backup_info, check_ssh,
    collect_device_info, collect_status,
    now, ssh_command, summarize, validate_connection,
)

HERE = Path(__file__).resolve().parent
DEFAULT_MODEL = "gpt-5.4-mini"
CONTENT_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/fonts/chivo.woff2": ("fonts/chivo.woff2", "font/woff2"),
    "/fonts/jetbrains-mono.woff2": ("fonts/jetbrains-mono.woff2", "font/woff2"),
}


class Store:
    def __init__(self, directory):
        self.directory = directory
        self.file = directory / "connections.json"
        self.lock = Lock()
        if self.file.exists():
            self.state = json.loads(self.file.read_text(encoding="utf-8"))
        else:
            self.state = {
                "connections": [],
                "openai": {"model": DEFAULT_MODEL, "saved_key": False},
                "report": None,
            }

    def snapshot(self):
        with self.lock:
            return deepcopy(self.state)

    def edit(self, update):
        with self.lock:
            result = deepcopy(self.state)
            reply = update(result)
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            staged = None
            try:
                with NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.directory, delete=False
                ) as stream:
                    staged = Path(stream.name)
                    json.dump(result, stream, indent=2, ensure_ascii=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                staged.replace(self.file)
            finally:
                if staged is not None:
                    staged.unlink(missing_ok=True)
            self.state = result
            return reply

    def import_devices(self, legacy):
        devices = json.loads(legacy.read_text(encoding="utf-8"))
        if not isinstance(devices, list):
            raise ValueError("The import file must contain an array of connections.")
        items = [validate_connection(item) for item in devices]

        def merge(state):
            saved = state["connections"]
            existing = {(item["host"], item["port"], item["user"]) for item in saved}
            for item in items:
                fields = (item["host"], item["port"], item["user"])
                if fields not in existing:
                    saved.append({**item, "id": uuid4().hex})
                    existing.add(fields)

        self.edit(merge)


def find_connection(state, identifier):
    for item in state["connections"]:
        if item["id"] == identifier:
            return item
    raise ValueError("This connection is no longer in the list.")


def validate_model(model):
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise ValueError("Enter a valid OpenAI model ID.")
    return model


def key_source(openai):
    if openai["saved_key"]:
        return "keychain"
    return "environment" if os.environ.get("OPENAI_API_KEY") else None


def api_key(openai, one_time=None):
    if one_time:
        if not isinstance(one_time, str):
            raise ValueError("Enter the API key as text.")
        return one_time.strip()
    if openai["saved_key"]:
        return Keychain().read()
    return os.environ.get("OPENAI_API_KEY")


class Manager:
    def __init__(self, store):
        self.store = store
        self.token = secrets.token_urlsafe(32)
        self.helper = self.store.directory / "bluetooth-rfcomm"

    def state(self):
        state = self.store.snapshot()
        state["token"] = self.token
        state["openai"]["source"] = key_source(state["openai"])
        state["bluetooth_helper"] = self.helper.is_file() and os.access(self.helper, os.X_OK)
        for item in state["connections"]:
            item["backup_at"] = backup_info(item["backup_file"])
        return state

    def act(self, path, body):
        if path == "/api/save":
            item = validate_connection(body)

            def save(state):
                identifier = body.get("id")
                if identifier:
                    old = find_connection(state, identifier)
                    old.update(item)
                else:
                    identifier = uuid4().hex
                    state["connections"].append({**item, "id": identifier})
                return {"id": identifier}

            return self.store.edit(save)

        if path == "/api/remove":
            def remove(state):
                item = find_connection(state, body.get("id"))
                state["connections"].remove(item)
                if state["report"] and state["report"]["id"] == item["id"]:
                    state["report"] = None
                return {}

            return self.store.edit(remove)

        state = self.store.snapshot()
        if path == "/api/device-info":
            return collect_device_info(find_connection(state, body.get("id")), self.helper)

        if path in ("/api/check-draft", "/api/check"):
            item = (
                validate_connection(body) if path == "/api/check-draft"
                else find_connection(state, body.get("id"))
            )
            bluetooth = body.get("transport") == "bluetooth"
            result = check_ssh(item, self.helper, bluetooth)
            if bluetooth and result["state"] == "ready":
                result["command"] = shlex.join(ssh_command(item, self.helper, True))
            return result

        openai = state["openai"]
        if path == "/api/openai/save":
            model = validate_model(body.get("model"))
            supplied = body.get("key", "")
            if not isinstance(supplied, str) or len(supplied) > 512:
                raise ValueError("Enter a valid API key.")
            supplied = supplied.strip()
            if supplied and not all(33 <= ord(character) <= 126 for character in supplied):
                raise ValueError("Enter a valid API key.")
            remove_key = body.get("remove") is True

            def save_openai(new_state):
                existing = new_state["openai"]
                if supplied:
                    Keychain().write(supplied)
                    existing["saved_key"] = True
                elif remove_key:
                    Keychain().remove()
                    existing["saved_key"] = False
                existing["model"] = model
                return {}

            return self.store.edit(save_openai)

        if path == "/api/openai/models":
            key = api_key(openai, body.get("key"))
            return {"models": available_summary_models(key, openai["model"])}

        if path == "/api/openai/test":
            model = validate_model(body.get("model"))
            api_request(api_key(openai, body.get("key")), f"/models/{quote(model, safe='')}")
            return {"model": model, "checked_at": now()}

        if path == "/api/summary":
            item = find_connection(state, body.get("id"))
            key = api_key(openai, body.get("key"))
            if not key:
                raise OperationError("Add an OpenAI API key first.")
            model = validate_model(openai["model"])
            status = collect_status(item, self.helper)
            text = summarize(key, model, status)
            report = {"id": item["id"], "name": item["name"], "at": now(), "text": text}

            def record(new_state):
                find_connection(new_state, item["id"])
                new_state["report"] = report
                return report

            return self.store.edit(record)

        raise FileNotFoundError("Route not found.")


class Handler(BaseHTTPRequestHandler):
    def access_allowed(self):
        authority = f"127.0.0.1:{self.server.server_port}"
        origin = f"http://{authority}"
        return (
            self.headers.get_all("Host") == [authority]
            and self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")
            and self.headers.get("Origin") in (None, origin)
        )

    def do_GET(self):
        if not self.access_allowed():
            self.json_response(403, {"error": "Use the local Remote Manager URL."})
        elif self.path == "/api/state":
            self.json_response(200, self.server.manager.state())
        elif self.path in ASSETS:
            file, content_type = ASSETS[self.path]
            self.content(200, content_type, (HERE / file).read_bytes())
        else:
            self.json_response(404, {"error": "Page not found."})

    def do_POST(self):
        token = self.headers.get("X-Manager-Token", "")
        if (
            not self.access_allowed()
            or not token.isascii()
            or not hmac.compare_digest(token, self.server.manager.token)
            or self.headers.get_content_type() != "application/json"
        ):
            self.json_response(403, {"error": "This action requires the local manager."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 16384:
                raise ValueError("Request size is invalid.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            result = self.server.manager.act(self.path, body)
        except FileNotFoundError:
            self.json_response(404, {"error": "Action not found."})
        except (json.JSONDecodeError, UnicodeError):
            self.json_response(400, {"error": "The request is not valid JSON."})
        except (KeychainError, ValueError, OperationError) as error:
            self.json_response(400, {"error": str(error)})
        except OSError:
            self.json_response(500, {"error": "The local operation could not be completed."})
        else:
            self.json_response(200, result)

    def json_response(self, status, data):
        self.content(status, "application/json; charset=utf-8", json.dumps(data).encode())

    def content(self, status, content_type, data):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, message, *args):
        pass


def main():
    default_data = Path.home() / "Library" / "Application Support" / "Hejlab Remote Manager"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--import-devices", type=Path)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    directory = Path(os.environ.get("REMOTE_MANAGER_DATA_DIR", default_data)).expanduser()
    store = Store(directory)
    if args.import_devices:
        store.import_devices(args.import_devices)
        print(f"Imported connections to {store.file}")
        return

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.manager = Manager(store)
        print(f"Remote Manager: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
