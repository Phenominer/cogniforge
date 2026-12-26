"""Exercise the local graph search UI with a disposable organization."""
from playwright.sync_api import sync_playwright
from tests.test_graph_search import GraphSearch


def check():
    fixture = GraphSearch()
    try:
        fixture.setUp()
        fixture.index()
        fixture.c.headers.pop("Authorization")
        with sync_playwright() as engine:
            browser = engine.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def serve(route):
                req = route.request
                result = fixture.c.request(req.method, req.url, headers=req.headers, content=req.post_data)
                route.fulfill(status=result.status_code, headers=dict(result.headers), body=result.content)

            page.route("**/*", serve)
            page.goto("http://testserver/knowledge")
            page.locator("#account").click()
            page.locator("#email").fill("owner@example.org")
            page.locator("#pass").fill("Testing-only-passphrase")
            page.locator("#pass").press("Enter")
            page.get_by_text("AI allowlist", exact=True).click()
            page.locator("dialog h2").get_by_text("AI field allowlist", exact=True).wait_for()
            assert page.locator(".graphSearch h2").inner_text() == "Metadata search · Catalog"
            page.locator("#close").click()
            page.get_by_text("Open Database chat",exact=True).click()
            assert page.get_by_label("Database question").evaluate("el => el === document.activeElement")
            page.get_by_role("searchbox").fill("How are users connected to organizations?")
            page.get_by_role("searchbox").press("Enter")
            page.get_by_text("Published evidence", exact=True).wait_for()
            assert "organization_id" in page.locator(".graphSearch").inner_text()
            assert "Secret" not in page.locator(".graphSearch").inner_text()
            page.locator(".graphSearch article button").first.click()
            page.locator("#mapInfo").wait_for()
            page.locator("#close").click()
            page.get_by_text("Review definitions",exact=True).click()
            page.get_by_text("Member identifier",exact=True).wait_for()
            assert not errors, errors
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    check()
