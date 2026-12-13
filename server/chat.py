"""Private, single-process bridge. Credentials never enter the database."""
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager

if __package__:
    from . import mail_transport as mail
else:
    import mail_transport as mail


class Chat:
    def __init__(self, path, pairing=None):
        self.path = path
        self.pairing = pairing
        self.lock = threading.Lock()
        self.sessions = {}
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS messages(
                    seq INTEGER PRIMARY KEY, owner TEXT, peer TEXT, mid TEXT,
                    body TEXT, state TEXT, UNIQUE(owner,peer,mid));
                CREATE TABLE IF NOT EXISTS contacts(
                    owner TEXT, peer TEXT, PRIMARY KEY(owner,peer));
                CREATE TABLE IF NOT EXISTS cursors(
                    owner TEXT PRIMARY KEY, epoch INTEGER, uid INTEGER);
                UPDATE messages SET state='uncertain' WHERE state='sending';
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def expire(self):
        with self.lock:
            for key, (_, deadline) in list(self.sessions.items()):
                if deadline <= time.monotonic():
                    del self.sessions[key]

    def request(self, key, fields):
        action = fields["action"]
        self.expire()
        if action == "login":
            if self.pairing and not secrets.compare_digest(
                    fields.get("code", "").encode(), self.pairing.encode()):
                raise PermissionError
            account = mail.address(fields["address"])
            provider = next(k for k, v in mail.PROVIDERS.items() if account.split("@")[1] in v[2])
            auth = dict(provider=provider, address=account, password=fields["password"])
            if mail.run(dict(auth, action="check"))["states"] != ["imap_ok", "smtp_ok"]:
                raise PermissionError
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions.pop(key, None)
                self.sessions[token] = auth, time.monotonic() + 1800
            return {"account": account}, token
        with self.lock:
            if key not in self.sessions:
                raise PermissionError
            auth, _ = self.sessions[key]
            account = auth["address"]
            if action != "session" and fields.get("account") != account:
                raise PermissionError
            if action == "logout":
                del self.sessions[key]
                return {}, ""
            self.sessions[key] = auth, time.monotonic() + 1800
        if action == "session":
            return {"account": account}, None
        if action == "sync":
            self.sync(auth)
        elif action in ("add", "send"):
            peer = mail.address(fields["peer"])
            if peer == account:
                raise ValueError
            if action == "send":
                self.send(auth, peer, fields)
            else:
                with self.db() as db:
                    db.execute("INSERT OR IGNORE INTO contacts VALUES (?,?)", (account, peer))
        elif action != "history":
            raise ValueError
        with self.db() as db:
            chats = {r[0]: [] for r in db.execute("SELECT peer FROM contacts WHERE owner=?", (account,))}
            for r in db.execute("SELECT peer,mid,body,state FROM messages WHERE owner=? ORDER BY seq", (account,)):
                chats[r["peer"]].append(dict(r))
        return {"account": account, "chats": chats}, None

    def sync(self, auth):
        owner = auth["address"]
        with self.db() as db:
            last = db.execute("SELECT epoch,uid FROM cursors WHERE owner=?", (owner,)).fetchone()
        epoch, uid, items = mail.inbox(auth, *(last or (0, 0)))
        with self.db() as db:
            for peer, mid, body in items:
                if peer == owner:
                    continue
                db.execute("INSERT OR IGNORE INTO contacts VALUES (?,?)", (owner, peer))
                db.execute("INSERT OR IGNORE INTO messages VALUES(NULL,?,?,?,?, 'received')",
                           (owner, peer, mid, body))
            db.execute("""INSERT INTO cursors VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE
                          SET epoch=excluded.epoch,uid=excluded.uid
                          WHERE epoch!=excluded.epoch OR uid<excluded.uid""", (owner, epoch, uid))

    def send(self, auth, peer, fields):
        owner = auth["address"]
        mid = str(uuid.UUID(fields["id"]))
        body = fields["text"]
        if not mail.valid_text(body):
            raise ValueError
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO contacts VALUES (?,?)", (owner, peer))
            inserted = db.execute("INSERT OR IGNORE INTO messages VALUES(NULL,?,?,?,?, 'sending')",
                                  (owner, peer, mid, body))
            if not inserted.rowcount:
                return
        state = "uncertain"
        try:
            state = mail.run(dict(auth, action="send", recipient=peer, text=body), mid)["states"][0]
        finally:
            with self.db() as db:
                db.execute("UPDATE messages SET state=? WHERE owner=? AND peer=? AND mid=?",
                           (state, owner, peer, mid))
