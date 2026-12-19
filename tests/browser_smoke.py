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
    from core.models import Part, InstallationRequirement
    from playwright.sync_api import sync_playwright, expect
    part = Part.objects.create(part_number="BROWSER-001", description="Synthetic browser part")
    location = part.ensure_default_installation()
    location.drawing_refs.create(dwg="BROWSER-DWG")
    InstallationRequirement.objects.create(part=part, requirement_type="TORQUE", note="Synthetic note")
    base = "http://127.0.0.1:8765"
    server = subprocess.Popen([sys.executable, "manage.py", "runserver", "127.0.0.1:8765", "--noreload"])
    try:
        for _ in range(50):
            try:
                with urlopen(base, timeout=1):
                    break
            except OSError:
                time.sleep(.2)
        else:
            raise RuntimeError("Server failed to start")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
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
    finally:
        server.terminate()
        server.wait(timeout=15)

if __name__ == "__main__":
    main()
