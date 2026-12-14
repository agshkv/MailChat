"""Integration check for cmd.exe, the actual batch launcher and Edge."""
import os
from pathlib import Path
from zipfile import ZipFile
import subprocess
import tempfile
import time
import sys
import traceback
from urllib.request import build_opener, ProxyHandler

from playwright.sync_api import sync_playwright, expect


def annotate(kind, error, tb):
    frames = [f.lineno for f in traceback.extract_tb(tb) if f.filename == __file__]
    print(f"::error::Windows launcher {kind.__name__}, lines {frames}: {str(error).partition(chr(10))[0][:160] or 'failed'}")
    sys.__excepthook__(kind, error, tb)


sys.excepthook = annotate


def launch():
    return subprocess.Popen(["cmd.exe", "/d", "/c", "call", str(batch)], cwd=base,
                            env=dict(os.environ, USERPROFILE=str(profile)),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")


url = "http://127.0.0.1:8765/"
with tempfile.TemporaryDirectory() as folder:
    base = Path(folder)
    profile = base / "Профиль"
    profile.mkdir()
    target = base / "Тест MailChat"
    target.mkdir()
    with ZipFile(next(Path.cwd().glob("MailChat-Windows-*.zip"))) as archive:
        archive.extractall(target)
    batch = target / "Start MailChat.bat"
    version = (target / "VERSION").read_text().strip()
    opener = build_opener(ProxyHandler({}))
    server = launch()
    try:
        for _ in range(60):
            if server.poll() is not None:
                raise RuntimeError(server.stdout.read())
            try:
                with opener.open(url, timeout=1) as response:
                    assert b'name="bridge"' in response.read()
                break
            except OSError:
                time.sleep(.5)
        else:
            raise TimeoutError("MailChat did not start")
        assert (profile / ".mailchat/history-8765.sqlite").is_file()
        second = launch()
        output = second.communicate(timeout=20)[0]
        assert second.returncode == 1 and "Порт 8765" in output, output
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(channel="msedge")
            page = browser.new_page()
            page.on("pageerror", lambda error: print("::error::" + error.message[:120]))
            page.goto(url, wait_until="domcontentloaded")
            expect(page).to_have_title("MailChat " + version)
            expect(page.locator("header .accent")).to_have_text(version)
            expect(page.locator("#rows")).to_contain_text("Подключить почту")
            page.click("#profile")
            expect(page.locator("#connect input[type=password]")).to_be_visible()
            page.fill("[name=address]", "test@example.invalid")
            page.fill("[name=password]", "dummy")
            page.click("#connect button")
            expect(page.locator("#authStatus")).to_contain_text("Проверьте адрес")
            expect(page.locator("[name=address]")).to_have_value("test@example.invalid")
            expect(page.locator("[name=password]")).to_have_value("")
            browser.close()
    finally:
        if server.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], check=False)
        server.wait(timeout=10)
        server.stdout.close()
    (target / "docs/chat.js").unlink()
    broken = launch()
    output = broken.communicate(timeout=20)[0]
    assert broken.returncode == 1 and "docs/chat.js" in output, output
