"""The kickoff mock web behind a fault proxy that can also drop connections.

Two mocks run: the sample corpus and a generated one. `use()` picks the live one.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve()
WEB = Path(os.environ.get("MOCKWEB_DIR") or
           HERE.parents[4] / "sf-buildathon-2026/challenges/dossier/web")
sys.path.insert(0, str(WEB))
from mockweb.__main__ import build_server  # noqa: E402

SAMPLE = WEB / "corpus/sample"
ADMIN = "spec-admin"


def method_of(path):
    if path.endswith("/search"):
        return "search"
    if path.endswith("/extract"):
        return "extract"
    if "/agents" in path:
        return "research"
    return "other"


class FakeWeb:
    def __init__(self, port, generated_dir):
        self.mocks = {}
        for name, path in (("sample", SAMPLE), ("gen", Path(generated_dir))):
            server = build_server(0, path, ADMIN)
            server.RequestHandlerClass.log_message = lambda *a: None
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.mocks[name] = f"http://127.0.0.1:{server.server_address[1]}"
        self.current = "sample"
        self.drop = set()      # "method" or "provider:method" whose POST gets no answer
        self.dropped = []      # (provider, method, request body)
        outer = self

        class Proxy(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def relay(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                method = method_of(self.path.split("?")[0])
                provider = self.path.split("/")[1]
                if self.command == "POST" and (method in outer.drop
                                               or f"{provider}:{method}" in outer.drop):
                    outer.dropped.append((self.path.split("/")[1], method,
                                          json.loads(body or b"{}")))
                    self.close_connection = True
                    return
                headers = {k: v for k, v in self.headers.items()
                           if k.lower() not in ("host", "content-length", "connection",
                                                "accept-encoding")}
                r = httpx.request(self.command, outer.mocks[outer.current] + self.path,
                                  content=body, headers=headers, timeout=30)
                self.send_response(r.status_code)
                if r.content:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(r.content)))
                self.end_headers()
                self.wfile.write(r.content)

            do_GET = do_POST = do_DELETE = relay

        class Server(ThreadingHTTPServer):
            request_queue_size = 128
            daemon_threads = True

        self.server = Server(("", port), Proxy)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def admin(self, verb, path, body=None):
        r = httpx.request(verb, self.mocks[self.current] + "/_mock" + path, json=body,
                          headers={"X-Mock-Admin": ADMIN}, timeout=10)
        r.raise_for_status()
        return r.json() if r.content else None

    def reset(self, corpus="sample", epoch=0):
        self.current = corpus
        self.drop = set()
        self.dropped = []
        self.admin("POST", "/reset", {"epoch": epoch})

    def fault(self, methods, mode, providers=("nimble", "tavily"), seconds=None):
        for provider in providers:
            ms = [m for m in methods if not (provider == "tavily" and m == "research")]
            body = {"provider": provider, "methods": ms, "mode": mode}
            if seconds is not None:
                body["seconds"] = seconds
            if ms:
                self.admin("POST", "/faults", body)

    def log(self):
        return self.admin("GET", "/log")["calls"]
