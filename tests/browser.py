"""Optional Chromium smoke test. Run from the repository root."""
import shutil
import subprocess
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

version = Path("VERSION").read_text().strip()
assert f'MARKETING_VERSION: "{version}"' in Path("project.yml").read_text()

with sync_playwright() as runtime:
    browser = runtime.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
    page = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    page.route("https://example.org/MailChat/**",
               lambda route: route.fulfill(path=Path("docs") / (route.request.url.split("/")[-1] or "index.html")))
    page.goto("https://example.org/MailChat/")
    expect(page.locator("#title")).to_have_text("Чаты")
    page.locator(".row").first.click()
    page.fill("#message", "draft")
    page.click("#back")
    page.locator(".row").nth(1).click()
    expect(page.locator("#message")).to_have_value("")
    page.click("#back")
    page.click("#profile")
    page.select_option("#theme", "light")
    page.select_option("#language", "en")
    expect(page.locator("#title")).to_have_text("Chats")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    page.click("#spaces")
    page.locator(".row").first.click()
    page.get_by_text("General", exact=True).click()
    page.click("#back")
    expect(page.locator("#title")).to_have_text("Work")
    page.click("#back")
    page.click("#profile")
    with page.expect_event("dialog") as notice:
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.click("#mailSetup")
    assert "local" in notice.value.message
    expect(page.locator('[type=password]')).to_have_count(0)
    with subprocess.Popen([sys.executable, "-u", "server/local_test.py"], stdout=subprocess.PIPE) as server:
        try:
            assert server.stdout.readline().startswith(b"MailChat:")
            page.goto("http://127.0.0.1:8765/")
            expect(page).to_have_title("MailChat " + version)
            expect(page.locator("header .accent")).to_have_text(version)
            page.click("#profile")
            page.fill("[name=address]", "test@example.invalid")
            page.fill("[name=password]", "dummy")
            page.click("#connect button")
            expect(page.locator("#authStatus")).to_contain_text("Проверьте адрес")
            expect(page.locator("[name=address]")).to_have_value("test@example.invalid")
            expect(page.locator("[name=password]")).to_have_value("")
        finally:
            server.terminate()
    browser.close()
    assert not errors, errors
