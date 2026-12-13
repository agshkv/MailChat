"""One-shot test transport. No credentials or messages are stored on disk."""
import imaplib
import re
import smtplib
import ssl
import uuid
from contextlib import suppress
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate

PROVIDERS = {
    "mail": ("imap.mail.ru", "smtp.mail.ru", {"mail.ru", "inbox.ru", "list.ru", "bk.ru", "internet.ru"}),
    "yandex": ("imap.yandex.ru", "smtp.yandex.ru", {"yandex.ru", "ya.ru", "yandex.com"}),
}
DOMAINS = set.union(*(entry[2] for entry in PROVIDERS.values()))
SUBJECT = "MailChat test v1"
LIMIT = 32768


def address(value, domains=DOMAINS):
    local, _, domain = value.lower().partition("@")
    if (not value.isascii() or domain not in domains or
            not re.fullmatch(r"[a-z0-9_+-][a-z0-9_.+-]{0,63}", local)
            or ".." in local or local.endswith(".")):
        raise ValueError
    return local + "@" + domain


def valid_text(text):
    return (0 < len(text) <= 4000 and bool(text.strip())
            and all(c in "\n\t" or c.isprintable() or c == "\u200d" for c in text))


def compose(sender, recipient, text):
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = address(sender)
    msg["To"] = address(recipient)
    msg["Subject"] = SUBJECT
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = f"<{uuid.uuid4()}@{sender.split('@')[1]}>"
    if not valid_text(text):
        raise ValueError
    msg.set_content(text, charset="utf-8", cte="base64")
    return msg


def parse(raw, account, peer):
    if len(raw) > LIMIT:
        return
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        for key in ("From", "To", "Subject", "Message-ID", "Content-Type", "Content-Transfer-Encoding"):
            if len(msg.get_all(key, [])) != 1 or msg[key].defects:
                return
        if (msg.defects or msg["Subject"] != SUBJECT or msg.is_multipart()
                or msg.get_content_type() != "text/plain" or msg.get_content_disposition()
                or msg.get_content_charset() != "utf-8"):
            return
        for key, expected in (("From", peer), ("To", account)):
            entries = msg[key].addresses
            if len(entries) != 1 or address(entries[0].addr_spec) != expected:
                return
        mid = str(msg["Message-ID"])
        if not re.fullmatch(r"<[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}@[a-z.]+>", mid):
            return
        text = msg.get_content(errors="strict").replace("\r\n", "\n").removesuffix("\n")
        if valid_text(text) and not msg.defects:
            return mid, text
    except Exception:
        # A malformed MIME item must not interrupt the rest of the batch.
        return


def receive(client, account, peer):
    status, data = client.uid("SEARCH", None, "HEADER", "Subject", f'"{SUBJECT}"', "FROM", f'"{peer}"')
    if status != "OK" or not data or not isinstance(data[0], bytes):
        raise imaplib.IMAP4.error
    batch = {}
    for uid in reversed(data[0].split()[-20:]):
        if not uid.isdigit():
            raise imaplib.IMAP4.error
        status, parts = client.uid("FETCH", uid, f"(BODY.PEEK[]<0.{LIMIT + 1}>)")
        if status != "OK":
            raise imaplib.IMAP4.error
        for part in parts:
            if isinstance(part, tuple):
                item = parse(part[1], account, peer)
                if item:
                    batch.setdefault(item[0], item[1])
    return list(batch.values())


def run(fields):
    action = fields["action"]
    imap, smtp, domains = PROVIDERS[fields["provider"]]
    account = address(fields["address"], domains)
    password = fields["password"]
    if action not in ("check", "send", "receive") or not re.fullmatch(r"[ -~]{1,256}", password):
        raise ValueError
    peer = address(fields["recipient"]) if action != "check" else None
    if action == "send":
        message = compose(account, peer, fields["text"].replace("\r\n", "\n"))
    ctx = ssl.create_default_context()
    results = []
    items = []
    if action != "send":
        try:
            with imaplib.IMAP4_SSL(imap, 993, ssl_context=ctx, timeout=12) as client:
                client.login(account, password)
                if client.select("INBOX", readonly=True)[0] != "OK":
                    raise imaplib.IMAP4.error
                if action == "receive":
                    items = receive(client, account, peer)
                results.append("imap_ok")
        except (OSError, imaplib.IMAP4.error, ValueError):
            results.append("imap_error")
    if action != "receive":
        state = "smtp_error"
        try:
            client = smtplib.SMTP_SSL(smtp, 465, context=ctx, timeout=12)
            try:
                client.login(account, password)
                state = "smtp_ok"
                if action == "send":
                    state = "uncertain"
                    refused = client.send_message(message, from_addr=account, to_addrs=[peer])
                    state = "rejected" if refused else "accepted"
            finally:
                with suppress(OSError, ValueError):
                    client.quit()
                client.close()
        except (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused):
            if state == "uncertain":
                state = "rejected"
        except (OSError, ValueError):
            pass
        results.append(state)
    return {"states": results, "messages": items}
