"""Local-only mail connectivity test. Python 3.10+, standard library."""
import imaplib
import smtplib
import ssl
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs
from email.message import EmailMessage

ROOT = Path(__file__).resolve().parent.parent / "docs"
HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
TOKEN = secrets.token_urlsafe(32)
PROVIDERS = {
    "mail": ("imap.mail.ru", "smtp.mail.ru", {"mail.ru","inbox.ru","list.ru","bk.ru","internet.ru"}),
    "yandex": ("imap.yandex.ru", "smtp.yandex.ru", {"yandex.ru","ya.ru","yandex.com"}),
}
PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MailChat — тест почты</title><style>body{background:#151321;color:#fff3fa;font:16px system-ui;max-width:480px;margin:40px auto;padding:16px}input,select,button{box-sizing:border-box;width:100%;padding:12px;margin:7px 0;font:inherit;border-radius:10px;border:1px solid #63516f;background:#2b2538;color:white}button{background:#ff56a9;color:#241025}a{color:#63dfd3}pre{white-space:pre-wrap}</style><h1>Проверка почты</h1><p>Локальный тест. Используйте отдельный тестовый ящик и пароль приложения. Пароль не сохраняется. Письмо не имеет сквозного шифрования.</p><form id="f"><select name="provider"><option value="mail">Mail.ru</option><option value="yandex">Яндекс</option></select><input name="address" type="email" placeholder="Ваш адрес" required><input name="password" type="password" placeholder="Пароль приложения" autocomplete="off" required><input name="recipient" type="email" placeholder="Адрес получателя (для тестовой отправки)"><button name="action" value="check">Проверить IMAP и SMTP</button><button name="action" value="send">Отправить тестовое письмо</button></form><pre id="result" role="status"></pre><a href="/">Назад в MailChat</a><script>document.getElementById('f').onsubmit=async e=>{e.preventDefault();const f=e.currentTarget,d=new URLSearchParams(new FormData(f));d.set('action',e.submitter.value);const o=document.getElementById('result');o.textContent='Проверка…';for(const b of f.querySelectorAll('button'))b.disabled=true;try{const r=await fetch('/api/test',{method:'POST',headers:{'X-MailChat-Token':'__TOKEN__'},body:d});const j=await r.json();o.textContent=j.result}catch{o.textContent='Ошибка локального соединения'}finally{f.elements.password.value='';for(const b of f.querySelectorAll('button'))b.disabled=false}}</script></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def reply(self, body, status=200, mime="text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def result(self, value, status=200):
        self.reply(json.dumps({"result":value}, ensure_ascii=False).encode(), status, "application/json; charset=utf-8")
    def valid_host(self):
        return self.headers.get("Host") == f"{HOST}:{PORT}"
    def do_GET(self):
        if not self.valid_host():
            return self.result("Invalid host",403)
        if self.path == "/mail-setup":
            return self.reply(PAGE.replace("__TOKEN__", TOKEN).encode())
        if self.path == "/":
            return self.reply((ROOT / "index.html").read_bytes())
        if self.path == "/transport.js":
            return self.reply((ROOT / "transport.js").read_bytes(),mime="text/javascript; charset=utf-8")
        self.result("Not found",404)
    def do_POST(self):
        if not self.valid_host() or self.path != "/api/test" or self.headers.get("Origin") != ORIGIN or not secrets.compare_digest(self.headers.get("X-MailChat-Token",""),TOKEN):
            return self.result("Forbidden",403)
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=8192: return self.result("Invalid request",400)
            d={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode(),keep_blank_values=True).items()}
            imap,smtp,domains=PROVIDERS[d["provider"]]
            address=d["address"].strip()
            password=d["password"]
            action=d["action"]
            if address.count("@")!=1 or address.split("@")[-1].lower() not in domains or not password or action not in ("check","send"):
                return self.result("Проверьте адрес, провайдера и пароль приложения.",400)
            recipient=d.get("recipient","").strip()
            if action=="send" and (recipient.count("@")!=1 or any(c in recipient for c in "\r\n")):
                return self.result("Введите адрес получателя.",400)
        except (ValueError, KeyError, UnicodeError):
            return self.result("Некорректные данные",400)
        ctx=ssl.create_default_context()
        out=[]
        try:
            with imaplib.IMAP4_SSL(imap,993,ssl_context=ctx,timeout=12) as client:
                client.login(address,password)
                status,_=client.select("INBOX",readonly=True)
                out.append("IMAP: вход успешен" if status=="OK" else "IMAP: папка недоступна")
        except (OSError,imaplib.IMAP4.error):
            out.append("IMAP: ошибка соединения или авторизации")
        try:
            with smtplib.SMTP_SSL(smtp,465,context=ctx,timeout=12) as client:
                client.login(address,password)
                out.append("SMTP: вход успешен")
                if action=="send":
                    msg=EmailMessage()
                    msg["From"]=address
                    msg["To"]=recipient
                    msg["Subject"]="MailChat test"
                    msg.set_content("Тестовое сообщение MailChat. Сквозного шифрования нет.")
                    refused=client.send_message(msg)
                    out.append("SMTP: письмо принято сервером" if not refused else "SMTP: получатель отклонён")
        except (OSError,smtplib.SMTPException,ValueError):
            out.append("SMTP: ошибка соединения, авторизации или отправки; доставка не подтверждена")
        self.result("\n".join(out))

if __name__=="__main__":
    print(f"MailChat: {ORIGIN} (only this computer)")
    ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
