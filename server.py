#!/usr/bin/env python3
"""HTTP server for Gemnava CRM. Uses only the Python standard library."""

import argparse
import json
import mimetypes
import os
import posixpath
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from crm.api import COOKIE_NAME, CrmApi
from crm.database import db_connect, init_db
from crm.errors import ApiError
from crm.migrations import run_migrations
from crm.seed import seed_database, upgrade_existing_tenants

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")
DEFAULT_DB = os.path.join(ROOT, "data", "gemnava.db")
MAX_BODY = 2_000_000

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def prepare_database(db_path):
    """Create or upgrade the schema, then seed demo data when the database is empty."""
    init_db(db_path)
    conn = db_connect(db_path)
    try:
        run_migrations(conn)
        seeded = seed_database(conn)
        if not seeded:
            upgrade_existing_tenants(conn)
        return seeded
    finally:
        conn.close()


def make_handler(api):
    class Handler(BaseHTTPRequestHandler):
        server_version = "GemnavaCRM/0.1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def _cookie_token(self):
            raw = self.headers.get("Cookie") or ""
            for part in raw.split(";"):
                name, sep, value = part.strip().partition("=")
                if sep and name == COOKIE_NAME:
                    return value.strip()
            return None

        def _send_json(self, status, payload, set_cookie=None):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if set_cookie:
                self.send_header("Set-Cookie", set_cookie)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_text(self, status, text):
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _read_body(self):
            self._raw_body = b""
            raw_len = self.headers.get("Content-Length")
            if not raw_len:
                return None
            try:
                length = int(raw_len)
            except ValueError:
                raise ApiError(400, "Invalid Content-Length header.")
            if length > MAX_BODY:
                raise ApiError(413, "Request body is too large.")
            raw = self.rfile.read(length) if length > 0 else b""
            self._raw_body = raw
            if not raw:
                return None
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise ApiError(400, "Request body must be valid JSON.")

        def _handle_api(self, method):
            parsed = urlsplit(self.path)
            self._raw_body = b""
            try:
                body = self._read_body() if method in ("POST", "PUT", "PATCH", "DELETE") else None
                headers = {key.lower(): value for key, value in self.headers.items()}
                status, payload, cookie = api.handle(
                    method,
                    unquote(parsed.path),
                    parse_qs(parsed.query),
                    body,
                    self._cookie_token(),
                    raw_body=self._raw_body,
                    headers=headers,
                    remote_addr=self.client_address[0] if self.client_address else None,
                )
            except ApiError as exc:
                status, payload, cookie = exc.status, exc.to_dict(), None
            except Exception:
                traceback.print_exc()
                status, payload, cookie = 500, {"error": "An unexpected server error occurred."}, None
            self._send_json(status, payload, cookie)

        def _serve_static(self, path):
            if path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            rel = "index.html" if path == "/" else unquote(path.lstrip("/"))
            rel = posixpath.normpath(rel)
            web_root = os.path.realpath(WEB_DIR)
            full = os.path.realpath(os.path.join(WEB_DIR, rel))
            if (
                rel == "."
                or rel.startswith("..")
                or rel.startswith("/")
                or not (full == web_root or full.startswith(web_root + os.sep))
                or not os.path.isfile(full)
            ):
                self._send_text(404, "Not found")
                return
            ext = os.path.splitext(full)[1].lower()
            content_type = STATIC_TYPES.get(ext) or mimetypes.guess_type(full)[0] or "application/octet-stream"
            with open(full, "rb") as handle:
                data = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _dispatch(self, method):
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                self._handle_api(method)
            elif method == "GET":
                self._serve_static(path)
            else:
                self._send_json(405, {"error": "Method not allowed."})

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return Handler


class CrmHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(db_path=None, host="0.0.0.0", port=3000):
    """Create a ready-to-run server. Pass port=0 to pick a free port."""
    db_path = db_path or os.environ.get("GEMNAVA_DB") or DEFAULT_DB
    prepare_database(db_path)
    api = CrmApi(db_path)
    return CrmHTTPServer((host, port), make_handler(api))


def main():
    parser = argparse.ArgumentParser(description="Run the Gemnava CRM starter server.")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "3000")))
    parser.add_argument("--db", default=os.environ.get("GEMNAVA_DB") or DEFAULT_DB)
    args = parser.parse_args()

    server = create_server(args.db, args.host, args.port)
    port = server.server_address[1]
    print(f"Gemnava CRM is running at http://localhost:{port}", flush=True)
    print(f"Database: {os.path.abspath(args.db)}", flush=True)
    if os.environ.get("GEMNAVA_WORKER", "0") == "1":
        import threading
        import time as _time
        from worker import run_once

        def _loop():
            while True:
                try:
                    run_once(args.db)
                except Exception as exc:  # keep the web server alive
                    print(f"worker error: {exc}", file=sys.stderr, flush=True)
                _time.sleep(5)

        threading.Thread(target=_loop, daemon=True).start()
        print("In-process job worker enabled (GEMNAVA_WORKER=1).", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Gemnava CRM.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
