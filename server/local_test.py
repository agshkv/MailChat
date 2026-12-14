"""Run locally with python3 server/local_test.py."""
import argparse
import ipaddress
import json
import os
import ssl
import sys
from http.cookies import SimpleCookie
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

if __package__:
    from .chat import Chat
    from .mail_transport import run
else:
    from chat import Chat
    from mail_transport import run

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT.parent / "VERSION").read_text(encoding="ascii").strip()
if len(VERSION.split(".")) != 3 or not all(n.isdigit() for n in VERSION.split(".")):
    raise ValueError("VERSION")
HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
TOKEN = secrets.token_urlsafe(32)


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
            pass  # The device disconnected while a mail operation was in flight.

    def log_message(self, *_):
        pass

    def reply(self, body, status=200, mime="text/html", cookie=None):
        self.send_response(status)
        if cookie is not None:
            flags = "; Secure" if self.secure else ""
            if not cookie:
                flags += "; Max-Age=0"
            self.send_header("Set-Cookie", f"{self.cookie_name}={cookie}; HttpOnly; SameSite=Strict; Path=/{flags}")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        scripts = "'self' 'unsafe-inline'" if self.path == "/mail-setup" else "'self'"
        self.send_header("Content-Security-Policy",
                         f"default-src 'self'; style-src 'unsafe-inline'; script-src {scripts}; "
                         "frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @property
    def secure(self):
        return ORIGIN.startswith("https://")

    @property
    def cookie_name(self):
        return "__Host-mailchat" if self.secure else "mailchat"

    def valid_host(self):
        return self.headers.get_all("Host") == [f"{HOST}:{PORT}"]

    def do_GET(self):
        if not self.valid_host():
            return self.reply(b"", 403)
        if self.path == "/mail-setup" and not self.secure:
            return self.reply((ROOT / "setup.html").read_bytes().replace(b"__TOKEN__", TOKEN.encode()))
        docs = ROOT.parent / "docs"
        if self.path == "/offline-worker.js":
            return self.reply((ROOT / "offline-worker.js").read_bytes().replace(b"__VERSION__", VERSION.encode()), mime="text/javascript")
        if self.path in ("/", "/offline"):
            page = (docs / "index.html").read_bytes().replace(
                b"<title>MailChat</title>", f'<title>MailChat {VERSION}</title><meta name="version" content="{VERSION}">'.encode())
        if self.path == "/offline":
            return self.reply(page.replace(b"<!--bridge-->", b'<meta name="bridge" content="offline">'))
        if self.path == "/":
            return self.reply(page.replace(b"<!--bridge-->", f'<meta name="bridge" content="{TOKEN}">'.encode()))
        if self.path in ("/transport.js", "/language.js", "/chat.js", "/app.js"):
            return self.reply((docs / self.path[1:]).read_bytes(), mime="text/javascript")
        self.reply(b"", 404)

    def do_POST(self):
        if (not self.valid_host() or self.path not in (["/api/chat"] if self.secure else ["/api/test", "/api/chat"])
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
            cookie = None
            if self.path == "/api/chat":
                cookies = SimpleCookie(self.headers.get("Cookie", ""))
                key = cookies[self.cookie_name].value if self.cookie_name in cookies else ""
                result, cookie = self.server.chat.request(key, dict(pairs))
            else:
                result = run(dict(pairs))
        except PermissionError:
            return self.reply(b"", 401)
        except (ValueError, KeyError):
            return self.reply(b"", 400)
        except Exception:
            return self.reply(b"", 500)
        status = 401 if "auth" in result and "account" not in result else 200
        self.reply(json.dumps(result).encode(), status, mime="application/json", cookie=cookie)



class Bridge(ThreadingHTTPServer):
    def service_actions(self):
        self.chat.expire()


def private_ip(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Use a private LAN IPv4 address")
    return str(ip)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lan", type=private_ip)
    parser.add_argument("--cert")
    parser.add_argument("--key")
    args = parser.parse_args()
    if any(vars(args).values()) and not all(vars(args).values()):
        parser.error("--lan, --cert and --key must be provided together")
    pairing = None
    if args.lan:
        HOST, PORT = args.lan, 8766
        ORIGIN = f"https://{HOST}:{PORT}"
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(args.cert, args.key)
        pairing = secrets.token_urlsafe(16)
    os.umask(0o077)
    directory = Path.home() / ".mailchat"
    directory.mkdir(mode=0o700, exist_ok=True)
    with Bridge((HOST, PORT), Handler) as server:
        server.chat = Chat(directory / f"history-{PORT}.sqlite", pairing)
        if pairing:
            server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            if not sys.stderr.isatty():
                parser.error("LAN mode requires a private interactive terminal")
            print("Pairing code:", pairing, file=sys.stderr)
        print(f"MailChat: {ORIGIN}")
        server.serve_forever()
