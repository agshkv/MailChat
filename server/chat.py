"""Private, single-process bridge. Credentials never enter the database."""
from datetime import datetime, timezone
from pathlib import Path
import imaplib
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
        self.log_path = Path(str(path) + ".auth.log")
        self.lock = threading.Lock()
        self.sessions = {}
        self.sync_locks = {}
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS messages(
                    seq INTEGER PRIMARY KEY, owner TEXT, peer TEXT, mid TEXT,
                    body TEXT, state TEXT, UNIQUE(owner,peer,mid));
                CREATE TABLE IF NOT EXISTS contacts(
                    owner TEXT, peer TEXT, PRIMARY KEY(owner,peer));
                CREATE TABLE IF NOT EXISTS progress(
                    owner TEXT, folder TEXT, epoch INTEGER, uid INTEGER, PRIMARY KEY(owner,folder));
                CREATE TABLE IF NOT EXISTS uploads(
                    seq INTEGER PRIMARY KEY REFERENCES messages(seq));
                UPDATE messages SET state='uncertain' WHERE state='sending';
            """)

            if "created" not in {r["name"] for r in db.execute("PRAGMA table_info(messages)")}:
                db.execute("ALTER TABLE messages ADD created INTEGER NOT NULL DEFAULT 0")
                # v0.4 has no dates. Preserve IDs and backfill accepted messages only.
                db.execute("INSERT OR IGNORE INTO uploads SELECT seq FROM messages WHERE state='accepted'")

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

    def record_auth(self, provider, report):
        # Only internal provider keys and result codes. No raw server responses.
        line = (f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} "
                f"provider={provider} imap={report['imap']} smtp={report['smtp']}\n")
        with self.lock:
            try:
                if self.log_path.exists() and self.log_path.stat().st_size + len(line) > 65536:
                    self.log_path.replace(str(self.log_path) + ".1")
                with self.log_path.open("a", encoding="ascii", newline="") as log:
                    log.write(line)
            except OSError:
                # Diagnostics must not prevent a successful login.
                pass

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
            report = mail.check(auth)
            self.record_auth(provider, report)
            if report != {"imap": "ok", "smtp": "ok"}:
                return {"auth": report}, None
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions.pop(key, None)
                self.sessions[token] = auth, time.monotonic() + 1800
            return {"account": account, "auth": report}, token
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
            for r in db.execute("""SELECT peer,mid,body,state,uploads.seq IS NOT NULL AS pending
                                   FROM messages LEFT JOIN uploads USING(seq)
                                   WHERE owner=? ORDER BY created,mid,messages.seq""", (account,)):
                chats[r["peer"]].append(dict(r))
        return {"account": account, "chats": chats}, None

    def sync(self, auth):
        owner = auth["address"]
        with self.lock:
            guard = self.sync_locks.setdefault(owner, threading.Lock())
        with guard, mail.connect(auth) as client:
            self.pull(client, owner, "INBOX")
            self.archive_pending(client, owner)
            self.pull(client, owner, mail.ARCHIVE)

    def archive_pending(self, client, owner):
        with self.db() as db:
            rows = db.execute("""SELECT messages.* FROM uploads JOIN messages USING(seq)
                                 WHERE owner=? ORDER BY seq LIMIT 30""", (owner,)).fetchall()
        if rows:
            mail.select(client, mail.ARCHIVE)
        for row in rows:
            mail.archive(client, row)
            with self.db() as db:
                db.execute("DELETE FROM uploads WHERE seq=?", (row["seq"],))

    def pull(self, client, owner, folder):
        outgoing = folder == mail.ARCHIVE
        epoch = mail.select(client, folder)
        with self.db() as db:
            last = db.execute("SELECT uid FROM progress WHERE owner=? AND folder=? AND epoch=?",
                              (owner, folder, epoch)).fetchone()
        uid, items = mail.page(client, owner, outgoing, last[0] if last else 0)
        # Messages and their watermark commit atomically.
        with self.db() as db:
            for item in items:
                peer = item.recipient if outgoing else item.sender
                if peer == owner:
                    continue
                mid = item.mid[1:].split("@")[0] if outgoing else item.mid
                state = "accepted" if outgoing else "received"
                db.execute("INSERT OR IGNORE INTO contacts VALUES (?,?)", (owner, peer))
                db.execute("""INSERT INTO messages(owner,peer,mid,body,state,created)
                              VALUES(?,?,?,?,?,?) ON CONFLICT(owner,peer,mid)
                              DO UPDATE SET created=excluded.created WHERE messages.created=0""",
                           (owner, peer, mid, item.body, state, item.created))
            db.execute("INSERT OR REPLACE INTO progress VALUES(?,?,?,?)", (owner, folder, epoch, uid))

    def send(self, auth, peer, fields):
        owner = auth["address"]
        mid = str(uuid.UUID(fields["id"]))
        created = int(time.time())
        body = fields["text"]
        if not mail.valid_text(body):
            raise ValueError
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO contacts VALUES (?,?)", (owner, peer))
            inserted = db.execute("INSERT OR IGNORE INTO messages VALUES(NULL,?,?,?,?, 'sending',?)",
                                  (owner, peer, mid, body, created))
            if not inserted.rowcount:
                return
        state = "uncertain"
        try:
            state = mail.run(dict(auth, action="send", recipient=peer, text=body), mid, created)["states"][0]
        finally:
            with self.db() as db:
                db.execute("UPDATE messages SET state=? WHERE owner=? AND peer=? AND mid=?",
                           (state, owner, peer, mid))

                if state == "accepted":
                    db.execute("INSERT INTO uploads VALUES(?)", (inserted.lastrowid,))
        if state == "accepted":
            # Never retry SMTP if IMAP is down. The next sync drains uploads.
            try:
                with self.lock:
                    guard = self.sync_locks.setdefault(owner, threading.Lock())
                with guard, mail.connect(auth) as client:
                    self.archive_pending(client, owner)
            except (OSError, imaplib.IMAP4.error):
                pass
