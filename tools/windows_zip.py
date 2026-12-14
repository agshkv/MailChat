"""Package the local web client only. Never include a worktree or user database."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
version = (root / "VERSION").read_text(encoding="ascii").strip()
files = [
    "Start MailChat.bat", "VERSION", "WINDOWS.md",
    "server/windows.py", "server/local_test.py", "server/mail_transport.py",
    "server/chat.py", "server/setup.html", "server/offline-worker.js",
    "docs/index.html", "docs/app.js", "docs/chat.js", "docs/language.js", "docs/transport.js",
]
with ZipFile(f"MailChat-Windows-{version}.zip", "w", ZIP_DEFLATED) as archive:
    for name in files:
        data = (root / name).read_bytes()
        if name.endswith(".bat"):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        archive.writestr(name, data)
