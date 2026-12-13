"""Optional Chromium smoke test. Run from the repository root."""
import shutil
import subprocess
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as runtime:
    browser = runtime.chromium.launch(executable_path=shutil.which("chromium"))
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
            page.click("#profile")
            page.click("#mailSetup")
            page.fill("[name=address]", "test@example.invalid")
            page.fill("[name=password]", "dummy")
            page.click("[value=check]")
            expect(page.locator("output")).to_contain_text("Проверьте поля")
            expect(page.locator("[name=password]")).to_have_value("")
            page.route("**/api/test", lambda route: route.fulfill(
                json={"states": ["imap_ok"], "messages": ["<script>test</script>"]}))
            page.fill("[name=password]", "dummy")
            page.click("[value=receive]")
            expect(page.locator("article")).to_have_text("<script>test</script>")
            expect(page.locator("article script")).to_have_count(0)
        finally:
            server.terminate()
    browser.close()
    assert not errors, errors
