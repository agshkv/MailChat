import http.client
import json
import secrets
import socket
import socketserver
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
            while line := self.rfile.readline():
                tag, cmd, rest = line.rstrip().split(b" ", 2) if line.count(b" ") >= 2 else (*line.split(), b"")
                if cmd == b"CAPABILITY":
                    write(b"* CAPABILITY IMAP4rev1")
                elif cmd == b"EXAMINE":
                    write(b"* 2 EXISTS")
                elif cmd == b"UID" and rest.startswith(b"SEARCH "):
                    write(b"* SEARCH 1 2")
                elif cmd == b"UID" and b"BODY.PEEK[]<0.32769>" in rest:
                    raw = self.server.box[-1]
                    write(b"* 1 FETCH (BODY[]<0> {%d}" % len(raw))
                    write(raw + b")")
                elif cmd == b"LOGOUT":
                    write(b"* BYE")
                    return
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

    def test_tls_round_trip(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        cert, key = folder + '/cert', folder + '/key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=localhost',
                        '-addext', 'subjectAltName=DNS:smtp.mail.ru,DNS:imap.yandex.ru,DNS:smtp.yandex.ru,DNS:imap.mail.ru'],
                       check=True, stderr=subprocess.DEVNULL)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        ports = {}
        box = []
        for host, port in [('smtp.mail.ru', 465), ('imap.yandex.ru', 993)]:
            srv = socketserver.TCPServer((web.HOST, 0), MailServer)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            srv.smtp = port == 465
            srv.drop = False
            srv.box = box
            if srv.smtp:
                smtp = srv
            ports[host, port] = self.enterContext(serve(srv))
        ports['smtp.yandex.ru', 465] = ports['smtp.mail.ru', 465]
        ports['imap.mail.ru', 993] = ports['imap.yandex.ru', 993]
        connect = socket.create_connection

        def local(endpoint, *args, **kwargs):
            if endpoint != (web.HOST, self.port):
                endpoint = (web.HOST, ports[endpoint])
            return connect(endpoint, *args, **kwargs)

        with patch.object(socket, 'create_connection', local):
            self.assertEqual(self.post()['states'], ['smtp_error'])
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
