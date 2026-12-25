"""Optional local Edge smoke check. Run python -m tests.browser_smoke with Playwright."""
from playwright.sync_api import sync_playwright

from tests.test_discovery import DiscoveryTest
from platform_modules.connections.tests.test_vault import example_ca
from unittest.mock import patch
from gateway import connect
from platform_modules.connections.access import grant


def check():
    fixture = DiscoveryTest()
    fixture.setUp()
    try:
        fixture.configure("data-access", "Sales", fixture.actor, "view", "discover", "review")
        with patch("builtins.input", side_effect=["db.example",""]), patch(
                "getpass.getpass", side_effect=["example","reader","synthetic"]):
            fixture.configure("secure-connect", "Warehouse", "PostgreSQL")
        fixture.configure("data-access", "Warehouse", fixture.actor, "view", "discover")
        fixture.client.headers.pop("Authorization")
        with connect(fixture.path) as db:
            grant(db,fixture.actor,None,True)
        with sync_playwright() as engine:
            browser = engine.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_default_timeout(4000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def serve(route):
                req = route.request
                response = fixture.client.request(req.method, req.url, headers=req.headers, content=req.post_data)
                route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

            page.route("**/*", serve)
            page.goto("http://testserver/")
            page.get_by_text("Connect data", exact=True).click()
            page.locator("#key").fill("Bearer key (shown once): " + fixture.key + "PS C:\\Lab>")
            page.get_by_text("Continue", exact=True).click()
            page.get_by_text("Open Connections").click()
            page.get_by_text("New connection",exact=True).click()
            page.locator("#ref").fill("Demo")
            page.locator("#host").fill("db.example")
            page.locator("#databaseName").fill("example")
            page.locator("#username").fill("test")
            page.locator("#secret").fill("synthetic")
            page.get_by_text("Save connection",exact=True).click()
            demo = page.locator("article").filter(has_text="Demo")
            with patch("platform_modules.connections.connectors.relational", side_effect=RuntimeError("database does not exist")):
                demo.get_by_text("Test connection").click()
                page.get_by_text("Database unavailable").wait_for()
            page.locator("dialog").get_by_text("Edit credentials").click()
            assert page.locator("#secret").input_value() == ""
            page.locator("#databaseName").fill("correct")
            page.locator("#username").fill("test")
            page.locator("#secret").fill("synthetic")
            page.get_by_text("Save credentials").click()
            page.locator("dialog").wait_for(state="hidden")
            with patch("platform_modules.connections.connectors.relational",return_value=None):
                demo.get_by_text("Test connection").click()
                page.get_by_text("Connection successful").wait_for()
            page.get_by_text("Done",exact=True).click()
            page.get_by_role("link",name="Data",exact=True).click()
            page.get_by_text("Connect data",exact=True).click()
            page.get_by_text("CSV · Sales").click()
            page.get_by_text("Run discovery").click()
            page.get_by_text("2 fields", exact=False).wait_for()
            page.set_viewport_size({"width":375,"height":810})
            with patch("platform_modules.connections.vault.discover",
                       side_effect=RuntimeError("certificate verify failed")):
                page.locator(".row").filter(has_text="Warehouse").get_by_text("Discover", exact=True).click()
                page.get_by_text("Certificate verification failed", exact=True).wait_for()
            page.locator("dialog").get_by_text("Upload CA certificate", exact=True).click()
            page.locator("#certificate").set_input_files(
                {"name":"example.crt","mimeType":"application/x-pem-file","buffer":example_ca().encode()})
            page.get_by_text("Review certificate", exact=True).click()
            page.get_by_text("Upload for approval").click()
            page.get_by_text("CA pending approval", exact=True).wait_for()
            page.get_by_text("CA pending approval", exact=True).click()
            page.get_by_text("Replace pending upload").click()
            page.locator("#certificate").set_input_files(
                {"name":"replacement.crt","mimeType":"application/x-pem-file","buffer":example_ca(example_ca()).encode()})
            page.get_by_text("Review certificate", exact=True).click()
            page.get_by_text("Replace and submit for approval").click()
            page.get_by_text("Pending certificate replaced", exact=False).wait_for()
            fixture.configure("data-access", "Warehouse", fixture.actor, "view", "manage-ca")
            page.get_by_text("Refresh", exact=True).click()
            page.locator(".row").filter(has_text="Warehouse").get_by_text("Discover", exact=True).wait_for(state="detached")
            page.get_by_text("CA pending approval", exact=True).click()
            page.get_by_text("Review upload", exact=True).click()
            page.get_by_text("Approve and trust").click()
            page.get_by_text("Custom CA", exact=True).wait_for()
            page.get_by_text("Reviews (2)").click()
            page.get_by_text("Review", exact=True).first.click()
            page.locator("#meaning").fill("Contact")
            page.get_by_text("Approve classification").click()
            page.get_by_text("Reviews (1)").wait_for()
            page.get_by_text("Catalog", exact=True).click()
            page.get_by_role("searchbox").fill("contact")
            assert page.locator(".row").count() == 1
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert not errors, errors
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    check()
