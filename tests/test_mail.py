import base64
import hashlib
import os
import shutil
import uuid
from pathlib import Path
import http.client
import json
import secrets
import socket
import socketserver
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import urlencode

from server import local_test as web, mail_transport as mail


@contextmanager
def serve(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


class MailServer(socketserver.StreamRequestHandler):
    def handle(self):
        def write(line):
            self.wfile.write(line + b"\r\n")

        if self.server.smtp:
            write(b"220 localhost")
            while line := self.rfile.readline():
                command = line.split()[0].upper()
                if command == b"EHLO":
                    write(b"250-localhost")
                    write(b"250 AUTH PLAIN")
                elif command == b"AUTH":
                    if self.server.deny:
                        write(b"535 invalid credentials")
                    else:
                        write(b"235 OK")
                elif command in (b"MAIL", b"RCPT"):
                    write(b"250 OK")
                elif command == b"DATA":
                    write(b"354 go")
                    body = []
                    while chunk := self.rfile.readline():
                        if chunk == b".\r\n":
                            break
                        body.append(chunk)
                    self.server.box.append(b"".join(body))
                    if self.server.drop:
                        return
                    write(b"250 OK")
                elif command == b"QUIT":
                    write(b"221 bye")
                    return
                else:
                    return
        else:
            write(b"* OK localhost")
            box = self.server.box
            while line := self.rfile.readline():
                tag, cmd, rest = line.rstrip().split(b" ", 2) if line.count(b" ") >= 2 else (*line.split(), b"")
                if cmd == b"CAPABILITY":
                    write(b"* CAPABILITY IMAP4rev1")
                elif cmd == b"EXAMINE":
                    box = self.server.archive if rest == b"MailChat-Sent" else self.server.box
                    write(b"* OK [UIDVALIDITY %d] stable" % self.server.epoch)
                    write(b"* %d EXISTS" % (2*len(box)))
                elif cmd == b"APPEND":
                    assert rest.startswith(b"MailChat-Sent ")
                    size = int(rest.split()[-1].strip(b"{}"))
                    write(b"+ send literal")
                    self.server.archive.append(self.rfile.read(size))
                    self.rfile.readline()
                    if self.server.fail_append:
                        return
                elif cmd == b"UID" and rest.startswith(b"SEARCH HEADER Message-ID"):
                    mid = rest.split()[-1].strip(b'"')
                    write(b"* SEARCH " + b" ".join(str(i+1).encode() for i, raw in enumerate(box) if mid in raw))
                elif cmd == b"UID" and rest.startswith(b"SEARCH "):
                    write(b"* SEARCH " + b" ".join(str(i+1).encode() for i in range(2*len(box))))
                elif cmd == b"UID" and b"BODY.PEEK[]<0.32769>" in rest:
                    raw = box[(int(rest.split()[1])-1)//2]
                    write(b"* 1 FETCH (BODY[]<0> {%d}" % len(raw))
                    write(raw + b")")
                elif cmd == b"LOGOUT":
                    write(b"* BYE")
                    return
                elif cmd == b"LOGIN" and self.server.deny:
                    write(tag + b" NO [AUTHENTICATIONFAILED] invalid")
                    continue
                elif cmd != b"LOGIN":
                    return
                write(tag + b" OK done")


class TestMail(unittest.TestCase):
    def setUp(self):
        original = socket.create_connection

        def loopback_only(endpoint, *args, **kwargs):
            if endpoint[0] != web.HOST:
                raise AssertionError("Non-local test connection")
            return original(endpoint, *args, **kwargs)

        self.enterContext(patch.object(socket, 'create_connection', loopback_only))
        self.sender = 'test-a@mail.ru'
        self.peer = 'test-b@yandex.ru'
        self.fields = dict(provider='mail', address=self.sender, recipient=self.peer,
                           password=secrets.token_hex(), action='send', text='Привет! 🌊\n<script>')
        self.port = self.enterContext(serve(web.ThreadingHTTPServer((web.HOST, 0), web.Handler)))

    def post(self, status=200, **headers):
        client = http.client.HTTPConnection(web.HOST, self.port, timeout=5)
        self.addCleanup(client.close)
        h = {'Host': web.ORIGIN[7:], 'Origin': web.ORIGIN, 'X-MailChat-Token': web.TOKEN,
             'Content-Type': 'application/x-www-form-urlencoded'}
        client.request('POST', '/api/test', urlencode(self.fields), h | headers)
        response = client.getresponse()
        self.assertEqual(response.status, status)
        body = response.read()
        self.assertNotIn(self.fields['password'].encode(), body)
        if body:
            return json.loads(body)

    def test_access(self):
        for headers in [{'Host': 'example.org'}, {'Origin': 'https://example.org'}, {'X-MailChat-Token': 'wrong'}]:
            self.post(403, **headers)

    def test_invalid(self):
        for key, value in [('address', 'other@ya.ru'), ('recipient', 'a@ya.ru\r\nBcc: b@mail.ru'),
                           ('text', ' '), ('text', 'a'*4001), ('password', 'a\r\nb')]:
            with patch.dict(self.fields, {key: value}):
                self.post(400)

    def test_filter(self):
        def make():
            return mail.compose(self.sender, self.peer, 'hello')
        msg = make()
        self.assertNotEqual(msg['Message-ID'], make()['Message-ID'])
        self.assertIsNone(mail.parse(msg.as_bytes(), self.sender, self.peer))
        for key, value in [('Subject', 'other'), ('Content-Type', 'text/html'), ('Message-ID', 'bad')]:
            msg = make()
            msg.replace_header(key, value)
            self.assertIsNone(mail.parse(msg.as_bytes(), self.peer, self.sender))
        self.assertIsNone(mail.parse(b'x'*32769, self.peer, self.sender))

    @contextmanager
    def mail_servers(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        cert, key = folder + '/cert', folder + '/key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=localhost',
                        '-addext', 'subjectAltName=IP:127.0.0.1,DNS:smtp.mail.ru,DNS:imap.yandex.ru,DNS:smtp.yandex.ru,DNS:imap.mail.ru'],
                       check=True, stderr=subprocess.DEVNULL)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        ports = {}
        box = []
        for host, port in [('smtp.mail.ru', 465), ('imap.yandex.ru', 993)]:
            srv = socketserver.TCPServer((web.HOST, 0), MailServer)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            srv.smtp = port == 465
            srv.deny = False
            srv.drop = False
            srv.box = box
            srv.archive = []
            srv.fail_append = False
            srv.epoch = 42
            if not srv.smtp:
                self.imap = srv
            if srv.smtp:
                smtp = srv
            ports[host, port] = self.enterContext(serve(srv))
        ports['smtp.yandex.ru', 465] = ports['smtp.mail.ru', 465]
        ports['imap.mail.ru', 993] = ports['imap.yandex.ru', 993]
        connect = socket.create_connection

        def local(endpoint, *args, **kwargs):
            if endpoint[0] != web.HOST:
                endpoint = (web.HOST, ports[endpoint])
            return connect(endpoint, *args, **kwargs)

        with patch.object(socket, 'create_connection', local):
            yield folder, ctx, cert, smtp

    def test_tls_round_trip(self):
        with self.mail_servers() as (_, _, cert, smtp):
            box = smtp.box
            self.assertEqual(self.post()['states'], ['smtp_error'])
            with patch.dict(self.fields, action='check'):
                self.assertEqual(self.post()['states'], ['imap_tls', 'smtp_tls'])
            self.assertFalse(box)
            with patch.dict('os.environ', SSL_CERT_FILE=cert):
                self.assertEqual(self.post()['states'], ['accepted'])
                with patch.dict(self.fields, provider='yandex', address=self.peer,
                                recipient=self.sender, action='receive'):
                    self.assertEqual(self.post(), dict(states=['imap_ok'], messages=[self.fields['text']]))
                    self.fields.update(action='send', text='Ответ')
                    self.assertEqual(self.post()['states'], ['accepted'])
                with patch.dict(self.fields, action='receive'):
                    self.assertEqual(self.post(), dict(states=['imap_ok'], messages=['Ответ']))
                with patch.dict(self.fields, action='check'):
                    self.assertEqual(self.post()['states'], ['imap_ok', 'smtp_ok'])
                smtp.drop = True
                self.assertEqual(self.post()['states'], ['uncertain'])
                self.assertEqual(len(box), 3)

    def test_chat(self):
        with self.mail_servers() as (folder, _, cert, smtp), patch.dict(os.environ, SSL_CERT_FILE=cert):
            database = Path(folder) / "chat.db"
            code = secrets.token_urlsafe()
            chat = web.Chat(database, code)
            login = dict(action="login", address=self.sender, password=self.fields["password"])
            with self.assertRaises(PermissionError):
                chat.request("", login)
            login["code"] = code
            _, a = chat.request("", login)
            _, b = chat.request("", dict(login, address=self.peer))
            with self.assertRaises(PermissionError):
                chat.request(b, dict(action="history", account=self.sender))
            send = dict(action="send", account=self.sender, peer=self.peer,
                        text="Hello 🌊", id=str(uuid.uuid4()))
            chat.request(a, send)
            result, _ = chat.request(a, send)
            self.assertEqual(result["chats"][self.peer][0]["state"], "accepted")
            self.assertEqual(len(smtp.box), 1)
            for _ in range(2):
                result, _ = chat.request(b, dict(action="sync", account=self.peer))
                items = result["chats"][self.sender]
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["body"], send["text"])
                self.assertEqual(items[0]["state"], "received")
            smtp.drop = True
            result, _ = chat.request(a, dict(send, id=str(uuid.uuid4())))
            self.assertIn("uncertain", [m["state"] for m in result["chats"][self.peer]])
            chat.request(a, dict(action="logout", account=self.sender))
            with self.assertRaises(PermissionError):
                chat.request(a, dict(action="session"))
            with patch('server.chat.time.monotonic', return_value=10**14):
                chat.expire()
            self.assertFalse(chat.sessions)
            chat = web.Chat(database, code)
            _, a = chat.request("", login)
            history, _ = chat.request(a, dict(action="history", account=self.sender))
            self.assertEqual(history, result)
            self.assertNotIn(login["password"].encode(), database.read_bytes())

    def test_bind(self):
        self.assertEqual(web.private_ip("192.168.1.10"), "192.168.1.10")
        for host in ("0.0.0.0", "127.0.0.1", "203.0.113.1", "8.8.8.8"):
            with self.assertRaises(ValueError):
                web.private_ip(host)

    @unittest.skipUnless(os.getenv("MAILCHAT_BROWSER"), "optional Playwright test")
    def test_two_browsers(self):
        from playwright.sync_api import sync_playwright, expect
        with self.mail_servers() as (folder, ctx, cert, smtp), patch.dict(os.environ, SSL_CERT_FILE=cert):
            server = web.Bridge((web.HOST, 0), web.Handler)
            code = secrets.token_urlsafe(16)
            server.chat = web.Chat(Path(folder) / "test.sqlite", code)
            server.socket = ctx.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            port = self.enterContext(serve(server))
            origin = f"https://127.0.0.1:{port}"
            self.enterContext(patch.multiple(web, PORT=port, ORIGIN=origin))
            pub = subprocess.check_output(["openssl", "x509", "-in", cert, "-pubkey", "-noout"])
            der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub)
            pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
            runtime = self.enterContext(sync_playwright())
            browser = runtime.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"),
                                              args=["--ignore-certificate-errors-spki-list=" + pin])
            errors = []

            def connect(address):
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(6000)
                page.goto(origin)
                page.click("#profile")
                page.fill("[name=address]", address)
                page.fill("[name=password]", self.fields["password"])
                page.fill("[name=code]", code)
                page.check("#connect input[type=checkbox]")
                if address == self.peer:
                    smtp.deny = True
                    page.click("#connect button")
                    expect(page.locator("#authStatus")).to_contain_text("IMAP · Вход выполнен")
                    expect(page.locator("#authStatus")).to_contain_text("SMTP · Логин или пароль отклонён")
                    expect(page.locator("[name=address]")).to_have_value(address)
                    expect(page.locator("[name=password]")).to_have_value("")
                    smtp.deny = False
                    page.fill("[name=password]", self.fields["password"])
                page.click("#connect button")
                expect(page.locator("header .accent")).to_have_text(address)
                cookie = page.context.cookies()[0]
                self.assertTrue(cookie["secure"] and cookie["httpOnly"])
                self.assertEqual(cookie["sameSite"], "Strict")
                return page

            a = connect(self.sender)
            b = connect(self.peer)
            a.once("dialog", lambda prompt: prompt.accept(self.peer))
            a.click("#add")
            a.fill("#message", "Привет 🌊")
            a.press("#message", "Enter")
            expect(a.locator(".bubble small")).to_have_text("Принято SMTP")
            expect(b.locator(".row strong")).to_have_text(self.sender, timeout=30000)
            b.click(".row")
            expect(b.locator(".incoming")).to_contain_text("Привет 🌊")
            b.fill("#message", "<script>reply</script>")
            b.press("#message", "Enter")
            expect(b.locator(".bubble small").last).to_have_text("Принято SMTP")
            expect(a.locator(".incoming")).to_contain_text("<script>reply</script>", timeout=30000)
            a.reload()
            a.click(".row")
            expect(a.locator(".bubble")).to_have_count(2)
            a.evaluate("navigator.serviceWorker.ready.then(() => true)")
            a.context.set_offline(True)
            a.reload()
            expect(a.locator("header .accent")).to_contain_text("Офлайн")
            a.click(".row")
            expect(a.locator(".bubble")).to_have_count(2)
            expect(a.locator("#form")).to_be_hidden()
            b.fill("#message", "while offline")
            b.press("#message", "Enter")
            expect(b.locator(".bubble")).to_have_count(3)
            expect(b.locator(".bubble small").last).to_have_text("Принято SMTP")
            a.context.set_offline(False)
            expect(a.locator(".bubble")).to_have_count(3, timeout=12000)
            expect(a.locator("#form")).to_be_visible()
            storage = a.evaluate("JSON.stringify(localStorage)")
            self.assertNotIn(self.fields["password"], storage)
            self.assertNotIn("Привет", storage)
            a.click("#back")
            a.click("#profile")
            a.click("#mailSetup")
            expect(a.locator("#rows")).to_contain_text("Подключить почту")
            self.assertEqual(len(smtp.box), 3)
            self.assertIsNone(a.evaluate("snapshot('read')"))
            self.assertFalse(errors, errors)
            browser.close()

    def test_independent_devices(self):
        with self.mail_servers() as (folder, _, cert, smtp), patch.dict(os.environ, SSL_CERT_FILE=cert):
            def device(name, address):
                bridge = web.Chat(Path(folder) / name)
                _, key = bridge.request("", dict(action="login", address=address,
                                                  password=self.fields["password"]))

                def request(action="sync", **params):
                    return bridge.request(key, dict(account=address, action=action, **params))[0]["chats"]
                return request

            desktop = device("desktop", self.sender)
            other = device("other", self.peer)
            self.imap.fail_append = True
            initial = desktop("send", peer=self.peer, id=str(uuid.uuid4()), text="first")
            self.assertTrue(initial[self.peer][0]["pending"])
            self.imap.fail_append = False
            desktop()  # APPEND succeeded but reply was lost.
            self.assertEqual(len(self.imap.archive), 1)
            other("send", peer=self.sender, id=str(uuid.uuid4()), text="reply")
            phone = device("phone", self.sender)
            self.assertEqual(phone("history"), {})
            self.assertEqual(phone(), desktop())
            self.assertCountEqual([m["body"] for m in phone()[self.peer]], ["first", "reply"])
            phone("send", peer=self.peer, id=str(uuid.uuid4()), text="from phone")
            self.imap.epoch += 1
            self.assertEqual(desktop(), phone())
            self.assertEqual(len(desktop()[self.peer]), 3)
            self.assertEqual(len(smtp.box), 3)
            self.assertEqual(len(self.imap.archive), 3)

    def test_upgrade(self):
        with self.mail_servers() as (folder, _, cert, smtp), patch.dict(os.environ, SSL_CERT_FILE=cert):
            path = Path(folder) / "old.sqlite"
            db = sqlite3.connect(path)
            with db:
                db.execute("""CREATE TABLE messages(seq INTEGER PRIMARY KEY, owner TEXT,
                            peer TEXT, mid TEXT, body TEXT, state TEXT, UNIQUE(owner,peer,mid))""")
                db.execute("CREATE TABLE contacts(owner TEXT,peer TEXT,PRIMARY KEY(owner,peer))")
                db.execute("INSERT INTO contacts VALUES(?,?)", (self.sender, self.peer))
                for state in ("accepted", "uncertain", "rejected"):
                    db.execute("INSERT INTO messages VALUES(NULL,?,?,?,?,?)",
                               (self.sender, self.peer, str(uuid.uuid4()), "old", state))
            db.close()
            chat = web.Chat(path)
            _, key = chat.request("", dict(action="login", address=self.sender, password=self.fields["password"]))
            for _ in range(2):
                result, _ = chat.request(key, dict(account=self.sender, action="sync"))
                self.assertEqual(len(result["chats"][self.peer]), 3)
            self.assertEqual(len(self.imap.archive), 1)
            self.assertFalse(smtp.box)

    def test_unsupported_envelope(self):
        message = mail.compose(self.sender, self.peer, "v1")
        message["X-MailChat-Version"] = "2"
        self.assertIsNone(mail.parse(message.as_bytes(), self.peer))

    def test_auth_failures(self):
        self.assertEqual(mail.username(self.sender), self.sender)
        self.assertEqual(mail.username(self.peer), "test-b")
        for exc, category in [
            (mail.smtplib.SMTPServerDisconnected("Connection unexpectedly closed: timed out"), "timeout"),
            (TimeoutError(), "timeout"), (socket.gaierror(), "network"),
            (ssl.SSLCertVerificationError(), "tls"),
            (mail.smtplib.SMTPAuthenticationError(535, b"invalid"), "credentials"),
            (mail.smtplib.SMTPAuthenticationError(534, b"blocked"), "refused"),
            (mail.imaplib.IMAP4.error("[AUTHENTICATIONFAILED] disabled"), "refused"),
        ]:
            self.assertEqual(mail.failure(exc), category)
        with self.mail_servers() as (folder, _, cert, smtp), patch.dict(os.environ, SSL_CERT_FILE=cert):
            database = Path(folder) / "login.db"
            chat = web.Chat(database)
            login = dict(action="login", address=self.peer, password=self.fields["password"])
            for imap_ok, smtp_ok in [(False, True), (True, False), (False, False), (True, True)]:
                self.imap.deny, smtp.deny = not imap_ok, not smtp_ok
                response, cookie = chat.request("", login)
                self.assertEqual(response["auth"], dict(imap="ok" if imap_ok else "credentials",
                                                        smtp="ok" if smtp_ok else "credentials"))
                self.assertEqual(bool(cookie), imap_ok and smtp_ok)
                self.assertEqual(bool(chat.sessions), bool(cookie))
            log = Path(str(database)+".auth.log").read_text()
            self.assertIn("provider=yandex imap=credentials smtp=ok", log)
            for secret in (self.peer, login["password"], cookie, web.TOKEN):
                self.assertNotIn(secret, log)
