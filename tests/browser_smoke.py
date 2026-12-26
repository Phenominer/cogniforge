"""Optional local Edge smoke check. Run python -m tests.browser_smoke with Playwright."""
import json
from playwright.sync_api import sync_playwright

from tests.test_discovery import DiscoveryTest
from platform_modules.connections.tests.test_vault import example_ca
from unittest.mock import patch
from gateway import connect
from platform_modules.connections.access import grant
from platform_modules.identity.store import bootstrap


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
        with connect(fixture.path) as db:
            invite = bootstrap(db,"owner@example.org")
            state = dict(revision=1,seen=1,fields={str(i):dict(name=f"fake-{i}") for i in range(11)})
            db.execute("""INSERT INTO connections VALUES('Sample models',(SELECT org_id FROM organization),
              'AI','https://example.org/v1/models',NULL,0,?)""",(json.dumps(state),))
            db.execute("INSERT INTO connection_credentials VALUES('Sample models',1,?)",(b'test',))
        with sync_playwright() as engine:
            browser = engine.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def serve(route):
                req = route.request
                response = fixture.client.request(req.method, req.url, headers=req.headers, content=req.post_data)
                route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

            page.route("**/*", serve)
            page.goto("http://testserver/")
            page.get_by_text("Connect data", exact=True).click()
            page.get_by_text("Use a service key").click()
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
            page.locator("#label").select_option("Internal")
            page.get_by_text("Approve classification").click()
            page.get_by_text("Reviews (1)").wait_for()
            page.get_by_text("Catalog", exact=True).click()
            page.get_by_role("searchbox").fill("contact")
            assert page.locator(".row").count() == 1
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.get_by_text("Sign out",exact=True).click()
            page.get_by_text("Sign in",exact=True).click()
            page.get_by_text("Join with invitation",exact=True).click()
            page.locator("#email").fill("owner@example.org")
            page.locator("#code").fill(invite)
            page.locator("#pass").fill("Synthetic-password-for-test")
            page.get_by_text("Activate account").click()
            page.get_by_text("Team",exact=True).click()
            page.get_by_text("Roles",exact=True).click()
            page.get_by_text("New role").click()
            page.locator("#roleName").fill("Curator")
            page.get_by_text("Save role").click()
            page.get_by_text("Curator",exact=True).wait_for()
            page.locator("#close").click()
            page.get_by_role("link",name="Knowledge",exact=True).click()
            page.get_by_text("Create graph",exact=True).click()
            page.get_by_text("Select visible").click()
            page.get_by_text("Preview plan").click()
            page.get_by_text("Create draft and open graph").click()
            page.locator("#branches input").first.check()
            page.locator("#newEntity").fill("People")
            page.get_by_text("Create entity",exact=True).click()
            page.get_by_text("belongs to",exact=True).click()
            page.get_by_text("Add relationship",exact=True).click()
            page.locator("#editEntity").fill("Contacts")
            page.get_by_text("Apply details",exact=True).click()
            page.get_by_text("Save draft",exact=True).click()
            page.get_by_text("Approve and publish").click()
            page.get_by_text("published",exact=True).wait_for()
            page.get_by_text("View graph",exact=True).click()
            page.locator(".graphEdge").get_by_text("belongs to").wait_for()
            page.locator("#entityList").get_by_text("Contacts").click()
            page.locator("#branches").get_by_text("→ belongs to").wait_for()
            assert not page.locator("#editEntity").count()
            page.locator("#close").click()
            page.get_by_role("link",name="Data",exact=True).click()
            page.get_by_text("11 models").wait_for()
            page.get_by_text("Reviews (1)").wait_for()
            page.get_by_text("View models",exact=True).click()
            page.get_by_role("searchbox").fill("fake-10")
            page.get_by_text("Configure",exact=True).click()
            page.get_by_text("Save profile",exact=True).click()
            with patch("platform_modules.connections.vault.unlock",return_value="test"), patch(
                    "platform_modules.orchestration.providers.ChatCompletions.generate",
                    return_value=("OK",{"total_tokens":5})) as provider:
                page.get_by_text("Test inference",exact=True).click()
                provider.assert_not_called()
                page.get_by_text("Send one request",exact=True).click()
                page.get_by_text("Model returned a text response.",exact=True).wait_for()
                provider.assert_called_once()
            page.get_by_role("link",name="Knowledge",exact=True).click()
            page.get_by_text("Create graph",exact=True).click()
            page.locator("dialog select").select_option(index=1)
            assert page.locator(".fieldList input:enabled").count() == 0
            page.get_by_text("Manage AI allowlist").click()
            page.get_by_text("Select visible").click()
            page.get_by_text("Save allowlist").click()
            page.get_by_text("Manage AI allowlist").wait_for()
            page.get_by_text("Select visible").click()
            assert page.locator(".fieldList input:checked").count() == 1
            assert page.locator(".fieldList input:disabled").count() == 1
            page.get_by_text("Bulk review",exact=True).click()
            page.get_by_text("Select matching").click()
            page.get_by_text("Preview approval").click()
            page.get_by_text("Back",exact=True).click()
            assert page.locator("#reviewList input:checked").count() == 1
            page.get_by_text("Preview approval").click()
            page.get_by_text("Approve 1 as Internal").click()
            page.get_by_text("Approved 1 suggested classifications",exact=False).wait_for()
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert not errors, errors
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    check()
