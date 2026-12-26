"""Exercise actual gateway, LangGraph, chat context and chart UI with a test SQL adapter."""

from playwright.sync_api import sync_playwright
from tests.test_intelligence import Chat


def check():
    fixture = Chat()
    try:
        fixture.setUp()
        fixture.c.headers.pop("Authorization")
        with sync_playwright() as engine:
            browser = engine.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def serve(route):
                req = route.request
                res = fixture.c.request(req.method, req.url, headers=req.headers, content=req.post_data)
                route.fulfill(status=res.status_code, headers=dict(res.headers), body=res.content)

            page.route("**/*", serve)
            page.goto("http://testserver/knowledge")
            page.locator("#account").click()
            page.locator("#email").fill("owner@example.org")
            page.locator("#pass").fill("Testing-only-passphrase")
            page.locator("#pass").press("Enter")
            box = page.get_by_label("Database question")
            box.fill("How many books?")
            box.press("Enter")
            page.get_by_text("Row count for library.books is 3.").wait_for()
            box.fill("Break that down by genre")
            box.press("Enter")
            page.locator(".chatChart").wait_for()
            assert "Fiction" in page.locator(".chatTable").inner_text()
            page.set_viewport_size(dict(width=390, height=844))
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.get_by_text("New chat", exact=True).click()
            assert not page.locator(".chatLog article").count()
            assert not errors, errors
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    check()
