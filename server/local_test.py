"""Run locally with python3 server/local_test.py."""
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

if __package__:
    from .mail_transport import run
else:
    from mail_transport import run

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
TOKEN = secrets.token_urlsafe(32)


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *_):
        pass

    def reply(self, body, status=200, mime="text/html"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get_all("Host") == [f"{HOST}:{PORT}"]

    def do_GET(self):
        if not self.valid_host():
            return self.reply(b"", 403)
        if self.path == "/mail-setup":
            return self.reply((ROOT / "setup.html").read_bytes().replace(b"__TOKEN__", TOKEN.encode()))
        docs = ROOT.parent / "docs"
        if self.path == "/":
            return self.reply((docs / "index.html").read_bytes())
        if self.path in ("/transport.js", "/language.js"):
            return self.reply((docs / self.path[1:]).read_bytes(), mime="text/javascript")
        self.reply(b"", 404)

    def do_POST(self):
        if (not self.valid_host() or self.path != "/api/test"
                or self.headers.get_all("Origin") != [ORIGIN]
                or not secrets.compare_digest(self.headers.get("X-MailChat-Token", "").encode(), TOKEN.encode())):
            return self.reply(b"", 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if (not 0 < size <= 65536 or self.headers.get_content_type() != "application/x-www-form-urlencoded"
                    or self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length")) != 1):
                raise ValueError
            body = self.rfile.read(size)
            pairs = parse_qsl(body.decode(), keep_blank_values=True, strict_parsing=True,
                              errors="strict", max_num_fields=6)
            if len(body) != size or len(dict(pairs)) != len(pairs):
                raise ValueError
            result = run(dict(pairs))
        except (ValueError, KeyError):
            return self.reply(b"", 400)
        except Exception:
            return self.reply(b"", 500)
        self.reply(json.dumps(result).encode(), mime="application/json")


if __name__ == "__main__":
    print(f"MailChat: {ORIGIN} (only this computer)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
