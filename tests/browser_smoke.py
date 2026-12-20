"""Browser smoke test against an isolated synthetic database; never use shop data."""
import os
import subprocess
import sys
import time
from urllib.request import urlopen

def main():
    if not os.environ.get("RM_DATA_DIR") or "synthetic" not in os.environ["RM_DATA_DIR"]:
        raise RuntimeError("Synthetic data directory required")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, os.getcwd())
    import django
    django.setup()
    from core.models import Part, InstallationRequirement, RemovalPackage, SoftwareFeedback
    from playwright.sync_api import sync_playwright, expect
    part = Part.objects.create(part_number="BROWSER-001", description="Synthetic browser part")
    second = Part.objects.create(part_number="BROWSER-002", description="Synthetic second part")
    second.ensure_default_installation()
    location = part.ensure_default_installation()
    location.drawing_refs.create(dwg="BROWSER-DWG")
    InstallationRequirement.objects.create(part=part, requirement_type="TORQUE", note="Synthetic note")
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL")
        assert cursor.fetchone()[0].lower() == "wal"
    connection.close()
    base = "http://127.0.0.1:8765"
    server = subprocess.Popen([sys.executable, "manage.py", "runserver", "127.0.0.1:8765", "--noreload"],
                              env=dict(os.environ, RM_SMTP_HOST="", RM_SMTP_FROM="", RM_FEEDBACK_EMAIL=""))
    try:
        for _ in range(50):
            try:
                with urlopen(base, timeout=1):
                    break
            except OSError:
                time.sleep(.2)
        else:
            raise RuntimeError("Server failed to start")
        # Exercise three simultaneous clients against the same local database.
        from concurrent.futures import ThreadPoolExecutor
        from urllib.request import build_opener, HTTPCookieProcessor, Request
        from urllib.parse import urlencode
        from http.cookiejar import CookieJar
        import threading
        barrier = threading.Barrier(3)
        def concurrent_client(index):
            cookies = CookieJar()
            client = build_opener(HTTPCookieProcessor(cookies))
            url = base + "/edit/BROWSER-001/add-location/"
            with client.open(url, timeout=10) as response:
                assert response.status == 200
            token = next(cookie.value for cookie in cookies if cookie.name == "csrftoken")
            payload = urlencode({"csrfmiddlewaretoken": token, "sta": str(300 + index),
                "drawings-TOTAL_FORMS": "1", "drawings-INITIAL_FORMS": "0",
                "drawings-0-dwg": "CONCURRENT-" + str(index)}).encode()
            barrier.wait(timeout=10)
            with client.open(Request(url, data=payload, headers={"Referer": url}), timeout=20) as response:
                assert response.status == 200
                assert "CONCURRENT-" + str(index) in response.read().decode()
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(concurrent_client, range(3)))
        assert part.installations.filter(sta__in=["300", "301", "302"]).count() == 3
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page.goto(base)
            from pathlib import Path
            preview_dir = Path(os.environ["RM_DATA_DIR"]) / "ui-preview"
            preview_dir.mkdir(exist_ok=True)
            page.screenshot(path=str(preview_dir / "home.png"), full_page=True)
            expect(page.get_by_role("link", name="Contact Me")).to_be_visible()
            page.get_by_role("link", name="Contact Me").click()
            expect(page.get_by_role("heading", name="Contact Me")).to_be_visible()
            expect(page.get_by_role("button", name="Send Feedback")).to_be_enabled()
            expect(page.get_by_text("Your feedback will still be saved", exact=False)).to_be_visible()
            page.get_by_label("Subject", exact=True).fill("Synthetic browser feedback")
            page.get_by_label("What would you like us to know?").fill("Synthetic feedback message")
            page.get_by_role("button", name="Send Feedback").click()
            expect(page.get_by_text("Your feedback was saved", exact=False)).to_be_visible()
            page.get_by_role("link", name="Return Home").click()
            for width in (1440, 768, 390):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Home horizontal overflow at {width}px"
                links = page.locator(".rm-nav-links a")
                assert links.all_text_contents()[-2:] == ["Help", "Contact Me"]
                help_box = page.get_by_role("link", name="Help", exact=True).bounding_box()
                contact_box = page.get_by_role("link", name="Contact Me", exact=True).bounding_box()
                assert help_box and contact_box and help_box["x"] < contact_box["x"]
                assert abs(help_box["y"] - contact_box["y"]) < 1, f"Support links not aligned at {width}px"
                page.get_by_role("link", name="Contact Me").click()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Feedback horizontal overflow at {width}px"
                page.get_by_role("link", name="Return Home").click()
            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("link", name="Help", exact=True).click()
            expect(page.get_by_role("heading", name="Removal Manager Help")).to_be_visible()
            for width in (1440, 768, 390):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Guide horizontal overflow at {width}px"
            page.get_by_role("link", name="Administrator handoff checklist", exact=True).click()
            assert page.url.endswith("#handoff")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("link", name="Parts Control", exact=True).click()
            # Create and search a reusable package from the real browser.
            page.get_by_role("link", name="Removal Packages", exact=True).click()
            page.get_by_role("link", name="+ New Package").click()
            page.get_by_label("Package name").fill("Synthetic recurring group")
            page.get_by_label("Search keywords").fill("fixture")
            page.locator("#package-part-filter").fill("BROWSER-001")
            page.locator('input[name="parts"][value="BROWSER-001"]').check()
            page.locator("#package-part-filter").fill("BROWSER-002")
            page.locator('input[name="parts"][value="BROWSER-002"]').check()
            expect(page.locator("#package-selected-count")).to_have_text("2 selected")
            page.get_by_role("button", name="Save Package").click()
            expect(page.get_by_role("heading", name="Synthetic recurring group")).to_be_visible()
            expect(page.get_by_role("link", name="BROWSER-001", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="BROWSER-002", exact=True)).to_be_visible()
            for width in (1440, 768, 390):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Package detail overflow at {width}px"
                page.get_by_role("link", name="Edit Package").click()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Package editor overflow at {width}px"
                page.get_by_role("link", name="Cancel").click()
            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("link", name="Revision History").click()
            expect(page.get_by_role("heading", name="Revision 1 · Current")).to_be_visible()
            page.get_by_role("link", name="Back to Package").click()
            page.get_by_role("link", name="Build Planning Request").click()
            expect(page.locator("select[name=parts]").first).to_have_value("BROWSER-001")
            expect(page.locator("select[name=parts]").nth(1)).to_have_value("BROWSER-002")
            page.get_by_role("button", name="Remove Entry").nth(1).click()
            page.locator("input[name=operations]").first.fill("010")
            page.get_by_role("button", name="Build Planning Request").click()
            expect(page.locator("#planning-message")).to_contain_text("BROWSER-001")
            expect(page.locator("#planning-message")).not_to_contain_text("BROWSER-002")
            page.get_by_role("link", name="Return Home").click()
            page.locator("#partSelect").select_option("BROWSER-001")
            expect(page.get_by_role("link", name="Synthetic recurring group", exact=False)).to_be_visible()
            page.screenshot(path=str(preview_dir / "home-selected.png"), full_page=True)
            page.get_by_role("link", name="Removal Packages", exact=True).click()
            page.locator("#package-search").fill("fixture")
            page.get_by_role("button", name="Search", exact=True).click()
            expect(page.get_by_role("link", name="Synthetic recurring group", exact=True)).to_be_visible()
            page.goto(base)
            page.locator("#partSearch").fill("BROWSER-DWG")
            page.get_by_role("button", name="Search", exact=True).click()
            page.locator("#partSelect").select_option("BROWSER-001")
            expect(page.get_by_role("heading", name="BROWSER-001")).to_be_visible()
            expect(page.get_by_text("Synthetic note", exact=True)).to_be_visible()
            page.get_by_role("link", name="+ Add Installation Location").click()
            page.locator("#id_sta").fill("200")
            page.locator("#id_drawings-0-dwg").fill("SECOND-DWG")
            page.get_by_role("button", name="+ Add Drawing Reference").click()
            page.locator("#id_drawings-1-dwg").fill("THIRD-DWG")
            page.get_by_role("button", name="Save Installation Location").click()
            expect(page.get_by_text("SECOND-DWG", exact=True)).to_be_visible()
            expect(page.get_by_text("THIRD-DWG", exact=True)).to_be_visible()
            page.get_by_role("link", name="Planning Requests", exact=True).click()
            page.locator("select[name=parts]").first.select_option("BROWSER-001")
            page.locator("input[name=operations]").first.fill("010")
            page.get_by_role("button", name="+ Add Planning Entry").click()
            page.locator("select[name=parts]").nth(1).select_option("BROWSER-001")
            page.locator("input[name=operations]").nth(1).fill("020")
            page.get_by_role("button", name="Build Planning Request").click()
            expect(page.locator("#planning-message")).to_contain_text("OP: 010")
            expect(page.locator("#planning-message")).to_contain_text("OP: 020")
            page.get_by_role("button", name="Copy Message").click()
            expect(page.locator("#copy-status")).to_have_text("Copied.")
            assert "OP: 020" in page.evaluate("navigator.clipboard.readText()")
            page.get_by_role("link", name="Return Home").click()
            page.locator("#partSelect").select_option("BROWSER-001")
            page.get_by_role("link", name="Flag for Deletion").click()
            page.locator("textarea[name=reason]").fill("Synthetic review")
            page.locator("form button[type=submit]").click()
            expect(page.get_by_text("Pending deletion review", exact=True)).to_be_visible()
            assert not errors, errors
            browser.close()
        # Django ORM must run outside Playwright's async context.
        assert SoftwareFeedback.objects.filter(subject="Synthetic browser feedback", email_status="not_configured").count() == 1
        # Two sessions edit the same revision concurrently; only one can commit.
        from urllib.error import HTTPError
        pkg = RemovalPackage.objects.get(name="Synthetic recurring group")
        revision = pkg.revision
        edit_url = base + f"/packages/{pkg.pk}/edit/"
        edit_barrier = threading.Barrier(2)
        def edit_client(index):
            cookies = CookieJar()
            client = build_opener(HTTPCookieProcessor(cookies))
            with client.open(edit_url, timeout=10):
                pass
            token = next(cookie.value for cookie in cookies if cookie.name == "csrftoken")
            data = urlencode({"csrfmiddlewaretoken": token, "name": pkg.name, "revision": revision,
                              "keywords": f"concurrent-{index}", "description": "Synthetic",
                              "parts": [part.pk, second.pk]}, doseq=True).encode()
            edit_barrier.wait(timeout=10)
            try:
                with client.open(Request(edit_url, data=data, headers={"Referer": edit_url}), timeout=20) as response:
                    return response.status
            except HTTPError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(edit_client, range(2))) == [200, 409]
        pkg.refresh_from_db()
        assert pkg.revision == revision + 1 and pkg.revisions.count() == 2 and pkg.parts.count() == 2
    finally:
        server.terminate()
        server.wait(timeout=15)

if __name__ == "__main__":
    main()
