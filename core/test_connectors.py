from decimal import Decimal
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse

from .hirf import index_pages, matching_pages, replace_reference, sync_hirf, extract_text
from .ivt import airplane_point, locator_for_part
from .models import Connector, Part, RemovalPackage, HIRFReference
from .parts_xml_import import boom_coordinates, analyze, import_records
from .removal_refs import connector_token
from .test_xml_import import xml_fixture


class ConnectorTests(TestCase):
    def data(self, identifier="TEST-C01", mate="TEST-P01"):
        return {"connector_id": identifier, "mating_part_number": mate, "coordinate_system": "airplane",
                "sta": "1.5", "bl": "-2", "wl": "3.2", "notes": "Synthetic",
                "drawings-TOTAL_FORMS": "1", "drawings-INITIAL_FORMS": "0", "drawings-0-dwg": "TEST-DWG",
                "drawings-0-sht": "1", "drawings-0-rev": "A",
                "requirements-TOTAL_FORMS": "1", "requirements-INITIAL_FORMS": "0",
                "requirements-0-requirement_type": "BOND", "requirements-0-note": "Test requirement"}

    def create(self, **kwargs):
        data = dict(connector_id="TEST-C01", coordinate_system="airplane", sta="1", bl="2", wl="3", mating_part_number="TEST-P01")
        data.update(kwargs)
        return Connector.objects.create(**data)

    def test_add_edit_search_dynamic_mating_and_duplicate(self):
        url = reverse("connector_add")
        self.assertContains(self.client.get(url), "Connector")
        response = self.client.post(url, self.data("test-c01"))
        self.assertEqual(response.status_code, 302)
        c = Connector.objects.get()
        self.assertEqual(c.connector_id, "TEST-C01")
        self.assertEqual(c.description, "TEST-C01 CONNECTOR")
        self.assertIsNone(c.mating_part)
        p = Part.objects.create(part_number="TEST-P01", description="Synthetic")
        self.assertEqual(c.mating_part, p)
        for q in (c.connector_id, p.pk, "TEST-DWG"):
            self.assertEqual(list(self.client.get(reverse("connector_home"), {"q": q}).context["connectors"]), [c])
        response = self.client.get(reverse("connector_home"), {"connector": c.pk})
        self.assertContains(response, "Locate in IVT")
        self.assertContains(response, p.pk)
        duplicate = self.client.post(url, self.data())
        self.assertContains(duplicate, "already exists")
        dwg, req = c.drawing_refs.get(), c.requirements.get()
        data = self.data("TEST-C02")
        data.update({"drawings-INITIAL_FORMS": "1", "drawings-0-id": str(dwg.pk),
                     "requirements-INITIAL_FORMS": "1", "requirements-0-id": str(req.pk)})
        response = self.client.post(reverse("connector_edit", args=[c.pk]), data)
        self.assertEqual(response.status_code, 302)
        c.refresh_from_db()
        self.assertEqual(c.connector_id, "TEST-C02")
        self.assertEqual(c.requirements.get().pk, req.pk)
        self.assertEqual(c.drawing_refs.get().pk, dwg.pk)

    def test_mixed_workflow_and_suggestions(self):
        c = self.create()
        c.requirements.create(requirement_type="TORQUE", note="Synthetic")
        c.drawing_refs.create(dwg="TEST-DWG")
        p = Part.objects.create(part_number="TEST-P01", description="Synthetic")
        loc = p.ensure_default_installation()
        token = connector_token(c)
        catalog = self.client.get(reverse("workspace")).context["catalog"]
        self.assertEqual(next(x for x in catalog if x["number"] == p.pk)["mates"], [token])
        data = {"parts": [token, p.pk], "operations": ["20", "10"], "locations": [str(c.pk), str(loc.pk)], "job_number": "TEST"}
        res = self.client.post(reverse("workspace"), data)
        self.assertEqual(res.status_code, 200)
        rows = res.context["rows"]
        self.assertEqual([x["op"] for x in rows], ["10", "20"])
        self.assertEqual(rows[1]["fields"][1]["value"], "CONNECTOR TEST-C01 M/W TEST-P01")
        res = self.client.post(reverse("planning_request_create"), {**data, "workspace": "1"})
        self.assertEqual(res.status_code, 200)
        message = res.context["planning_message"]
        self.assertLess(message.index("OP: 10"), message.index("OP: 20"))
        self.assertIn("CONNECTOR TEST-C01 M/W TEST-P01", message)
        self.assertIn("TORQUE", message)
        data["locations"][0] = "bad"
        self.assertEqual(self.client.post(reverse("workspace"), data).status_code, 400)

    def test_package_mixed_connector_only_and_protection(self):
        c = self.create(mating_part_number="")
        p = Part.objects.create(part_number="TEST-P01", description="Synthetic")
        res = self.client.post(reverse("package_create"), {"name": "Mixed", "parts": [p.pk], "connectors": [str(c.pk)]})
        self.assertEqual(res.status_code, 302)
        package = RemovalPackage.objects.get(name="Mixed")
        self.assertEqual(list(package.connectors.all()), [c])
        self.assertEqual(package.revisions.get().connector_ids, [c.connector_id])
        self.assertContains(self.client.get(reverse("package_detail", args=[package.pk])), c.connector_id)
        self.assertEqual(self.client.get(reverse("package_workspace", args=[package.pk])).context["initial"], [p.pk, connector_token(c)])
        with self.assertRaises(ProtectedError):
            c.delete()
        res = self.client.post(reverse("package_create"), {"name": "Connector only", "connectors": [str(c.pk)]})
        self.assertEqual(res.status_code, 302)

    def test_legacy_part_locator_only_when_frame_known_and_source_reuse(self):
        p = Part.objects.create(part_number="TEST-P01", description="Synthetic")
        loc = p.installations.create(sta="1", bl="2", wl="3")
        self.assertIsNone(locator_for_part(loc))
        loc.coordinate_system = "airplane"
        self.assertEqual(parse_qs(urlsplit(locator_for_part(loc)).query)["coords"], ["1.000000,2.000000,3.000000"])
        transformed = boom_coordinates((10., 20., 30.))
        reverted = airplane_point(transformed, "boom")
        for value, expected in zip(reverted, (10, 20, 30)):
            self.assertLess(abs(value - Decimal(expected)), Decimal("0.001"))
        import_records(analyze(xml_fixture(part_number="TEST-P02").read(), coordinate_mode="boom"))
        imported = Part.objects.get(pk="TEST-P02").installations.get()
        self.assertEqual(parse_qs(urlsplit(locator_for_part(imported)).query)["coords"], ["2.000000,3.000000,4.000000"])
        imported.sta = "0"
        self.assertNotEqual(parse_qs(urlsplit(locator_for_part(imported)).query)["coords"], ["2.000000,3.000000,4.000000"])

    def test_hirf_search_replacement_and_preserve_requirement(self):
        c = self.create(connector_id="TEST-C01")
        other = self.create(connector_id="TEST-C011", coordinate_system="boom")
        params = dict(coordinate_system="airplane", drawing="TEST-DWG", sheet="1", revision="A", filename="test.pdf", raw=b"synthetic")
        self.assertEqual(matching_pages("TEST-C01", ["TEST-C011"], index_pages(["TEST-C011"])), [])
        replace_reference(**params, pages=["TEST-C01"])
        c.refresh_from_db(); other.refresh_from_db()
        self.assertEqual(c.hirf_status, "found")
        self.assertEqual(other.hirf_status, "incomplete")
        req = c.requirements.get()
        self.assertTrue(req.automatic)
        sync_hirf(c)
        self.assertEqual(c.requirements.count(), 1)
        replace_reference(**{**params, "revision": "B"}, pages=["TEST-C011"])
        c.refresh_from_db()
        self.assertEqual(c.hirf_status, "review")
        self.assertEqual(c.requirements.get().pk, req.pk)
        sync_hirf(c)
        self.assertEqual(c.hirf_status, "review")

    def test_flag_and_admin_reference_permissions(self):
        c = self.create()
        self.assertEqual(self.client.post(reverse("connector_flag", args=[c.pk]), {"reason": "Review"}).status_code, 302)
        c.refresh_from_db()
        self.assertTrue(c.deletion_flagged_at)
        url = reverse("admin:core_hirfreference_upload")
        self.assertEqual(self.client.get(url).status_code, 302)
        user = get_user_model().objects.create_superuser(username="test-admin", password="test")
        self.client.force_login(user)
        self.assertContains(self.client.get(url), "Replace reference")
        bad = self.client.post(url, {"coordinate_system": "airplane", "drawing": "TEST", "sheet": "1",
            "revision": "A", "confirm": "on", "pdf": SimpleUploadedFile("bad.pdf", b"invalid")})
        self.assertContains(bad, "Choose a PDF")
        self.assertEqual(HIRFReference.objects.count(), 0)

    def test_xml_preview_override_and_deduplicate(self):
        from xml.etree.ElementTree import Element, SubElement, tostring
        from .parts_xml_import import NS
        from .connector_xml_import import analyze as analyze_connector, import_records as import_connector
        def fixture(x="1", conflicting=False):
            book = Element(NS + "Workbook")
            table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
            for values in [
                ["Connector ID", "X", "Y", "Z", "M/W", "Drawing"],
                ["TEST-C01", x, "2", "3", "TEST-P01", "TEST-DWG"],
                ["test-c01", "99" if conflicting else x, "2", "3", "TEST-P01", "TEST-DWG"],
            ]:
                row = SubElement(table, NS + "Row")
                for value in values:
                    SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
            return tostring(book)
        raw = fixture()
        user = get_user_model().objects.create_superuser(username="import-admin", password="test")
        self.client.force_login(user)
        url = reverse("admin:core_connector_import_xml")
        preview = self.client.post(url, {"action": "upload", "mode": "airplane",
            "xml": SimpleUploadedFile("test.xml", raw)})
        self.assertTrue(preview.context["token"])
        self.assertEqual(Connector.objects.count(), 0)
        self.assertEqual(self.client.post(url, {"action": "confirm", "token": preview.context["token"]}).status_code, 302)
        c = Connector.objects.get()
        c.requirements.create(requirement_type="TORQUE", note="Keep")
        c.notes = "Keep"
        c.save()
        report = analyze_connector(fixture("5"), "boom")
        self.assertFalse(report["errors"])
        import_connector(report)
        c.refresh_from_db()
        self.assertEqual(c.coordinate_system, "boom")
        self.assertEqual((c.sta, c.bl, c.wl), boom_coordinates((5., 2., 3.)))
        self.assertEqual(c.drawing_refs.count(), 1)
        self.assertEqual(c.notes, "Keep")
        self.assertEqual(c.requirements.count(), 1)
        self.assertEqual(Connector.objects.count(), 1)
        conflict = analyze_connector(fixture(conflicting=True), "airplane")
        self.assertTrue(conflict["errors"])
        with self.assertRaises(ValueError):
            import_connector(conflict)
