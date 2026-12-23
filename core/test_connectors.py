from decimal import Decimal
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse

from .hirf import index_pages, matching_pages, replace_reference, sync_hirf, extract_text, contents_entries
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

    def test_connector_form_matches_part_panel_layout(self):
        url = reverse("connector_add")
        response = self.client.get(url)
        self.assertContains(response, '<div class="rm-panel-title">Add Connector</div>', html=True)
        self.assertContains(response, '<div class="rm-panel-title">Install Location</div>', html=True)
        self.assertContains(response, '<div class="rm-panel-title">Installation Requirements</div>', html=True)
        self.assertContains(response, 'id="hirf-preview"')
        self.assertContains(response, 'id="id_drawings-__prefix__-dwg"')
        self.assertContains(response, 'id="id_requirements-__prefix__-requirement_type"')
        data = self.data()
        data.update({"drawings-TOTAL_FORMS": "2", "drawings-1-dwg": "TEST-DWG-2",
                     "drawings-1-sht": "2", "drawings-1-rev": "B",
                     "requirements-TOTAL_FORMS": "2", "requirements-1-requirement_type": "TORQUE",
                     "requirements-1-note": "Second requirement"})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        connector = Connector.objects.get()
        self.assertEqual(connector.drawing_refs.count(), 2)
        self.assertEqual(connector.requirements.count(), 2)
        edit = self.client.get(reverse("connector_edit", args=[connector.pk]))
        self.assertContains(edit, '<div class="rm-panel-title">Edit Connector</div>', html=True)
        self.assertContains(edit, "TEST-DWG-2")
        self.assertContains(edit, "Second requirement")
        self.assertContains(edit, 'id="id_drawings-0-DELETE"')

    def test_other_requirement_add_edit_and_planning(self):
        url = reverse("connector_add")
        self.assertContains(self.client.get(url), '<option value="OTHER">OTHER</option>', html=True)
        data = self.data()
        data.update({"requirements-0-requirement_type": "OTHER",
                     "requirements-0-note": "synthetic other note"})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        connector = Connector.objects.get()
        req = connector.requirements.get()
        self.assertEqual(req.requirement_type, "OTHER")
        self.assertEqual(req.note, "SYNTHETIC OTHER NOTE")
        detail = self.client.get(reverse("connector_home"), {"connector": connector.pk})
        self.assertContains(detail, "SYNTHETIC OTHER NOTE")
        edit_url = reverse("connector_edit", args=[connector.pk])
        self.assertContains(self.client.get(edit_url), '<option value="OTHER" selected>OTHER</option>', html=True)
        data.update({"drawings-INITIAL_FORMS": "1",
                     "drawings-0-id": str(connector.drawing_refs.get().pk),
                     "requirements-INITIAL_FORMS": "1", "requirements-0-id": str(req.pk),
                     "requirements-0-note": "updated other note"})
        self.assertEqual(self.client.post(edit_url, data).status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.note, "UPDATED OTHER NOTE")
        response = self.client.post(reverse("planning_request_create"), {
            "parts": [connector_token(connector)], "operations": ["10"],
            "locations": [str(connector.pk)], "job_number": "TEST", "workspace": "1",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("OTHER", response.context["planning_message"])
        self.assertIn("UPDATED OTHER NOTE", response.context["planning_message"])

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
        replace_reference(**params, pages=["1.2.3 TEST-C01 (Example label) ........ 10"])
        c.refresh_from_db(); other.refresh_from_db()
        self.assertEqual(c.hirf_status, "incomplete")
        self.assertEqual(other.hirf_status, "incomplete")
        replace_reference(**{**params, "coordinate_system": "boom"}, pages=["1.2.3 TEST-OTHER (Example) ....... 10"])
        c.refresh_from_db()
        self.assertEqual(c.hirf_status, "found")
        req = c.requirements.get()
        self.assertTrue(req.automatic)
        self.assertEqual(req.note, "1.2.3")
        sync_hirf(c)
        self.assertEqual(c.requirements.count(), 1)
        replace_reference(**{**params, "revision": "B"}, pages=["TEST-C011"])
        c.refresh_from_db()
        self.assertEqual(c.hirf_status, "review")
        self.assertEqual(c.requirements.get().pk, req.pk)
        sync_hirf(c)
        self.assertEqual(c.hirf_status, "review")

    def test_cross_reference_flags_preserve_category(self):
        c = self.create(connector_id="TEST-C01", coordinate_system="boom")
        params = dict(drawing="TEST-DWG", sheet="1", revision="A",
                      filename="test.pdf", raw=b"synthetic")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.3 TEST-C01 (Example) ....... 10"])
        c.refresh_from_db()
        self.assertEqual(c.coordinate_system, "boom")
        self.assertEqual(c.hirf_status, "review")
        self.assertEqual(c.hirf_evidence["review_reason"], "classification_mismatch")
        self.assertEqual(c.hirf_evidence["references"]["airplane"]["entries"][0]["section"], "1.2.3")
        replace_reference(**params, coordinate_system="boom",
                          pages=["1.2.4 TEST-C01 (Other example) ....... 11"])
        c.refresh_from_db()
        self.assertEqual(c.coordinate_system, "boom")
        self.assertTrue(c.hirf_evidence["both_documents"])
        self.assertNotIn("review_reason", c.hirf_evidence)
        self.assertEqual(c.hirf_status, "found")

    def test_contents_labels_exact_and_deduplicated(self):
        pages = [
            "1.2.3 TEST-C01 (Example\nwrapped label) ....... 10\n"
            "1.2.4 TEST-C011 (Other) ....... 11\n"
            "1.2.5 TEST-C02 (M/W TEST-C01) ....... 12\n"
            "1.2.6 TEST-C01 (Second label) ....... 13",
            "1.2.3 TEST-C01 (Example wrapped label) ....... 10",
            "Body mentions TEST-C01 without a contents entry.",
        ]
        entries = contents_entries("TEST-C01", pages, matching_pages("TEST-C01", pages, index_pages(pages)))
        self.assertEqual([e["section"] for e in entries], ["1.2.3", "1.2.6"])
        self.assertEqual(entries[0]["label"], "TEST-C01 (Example wrapped label)")
        self.assertEqual(entries[0]["pages"], [1, 2])

    def test_hirf_preview_before_save_is_read_only(self):
        params = dict(drawing="TEST-DWG", sheet="1", revision="A",
                      filename="test.pdf", raw=b"synthetic")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.3 TEST-C01 (Complete label) ....... 10"])
        replace_reference(**params, coordinate_system="boom",
                          pages=["1.2.4 TEST-OTHER (Other) ....... 11"])
        endpoint = reverse("connector_hirf_preview")
        response = self.client.get(endpoint, {"connector_id": " test-c01 "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["references"]["airplane"]["entries"][0]["label"],
                         "TEST-C01 (Complete label)")
        self.assertEqual(response.json()["references"]["boom"]["state"], "no_match")
        response = self.client.get(endpoint, {"connector_id": "TEST-C01", "coordinate_system": "boom"})
        self.assertEqual(response.json()["coordinate_system"], "boom")
        self.assertEqual(list(response.json()["references"]), ["boom", "airplane"])
        self.assertEqual(Connector.objects.count(), 0)
        self.assertEqual(self.client.get(endpoint, {"connector_id": "X" * 65}).status_code, 400)
        form = self.client.get(reverse("connector_add"))
        self.assertContains(form, "Both HIRF references are checked automatically")
        self.assertNotContains(form, '<option value="HIRF">')
        self.assertContains(form, endpoint)
        self.assertEqual(self.client.post(reverse("connector_add"), self.data()).status_code, 302)
        c = Connector.objects.get()
        self.assertEqual(c.requirements.get(automatic=True).note, "1.2.3")
        self.assertEqual(c.hirf_status, "found")

    def test_new_manual_hirf_entry_is_rejected(self):
        data = self.data()
        data["requirements-0-requirement_type"] = "HIRF"
        response = self.client.post(reverse("connector_add"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Connector.objects.count(), 0)

    def test_refresh_existing_hirf_notes_and_display_once(self):
        c = self.create()
        params = dict(drawing="TEST-DWG", sheet="1", revision="A",
                      filename="test.pdf", raw=b"synthetic")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.3 TEST-C01 (Old label) ....... 10"])
        replace_reference(**params, coordinate_system="boom",
                          pages=["1.2.4 TEST-OTHER (Other) ....... 11"])
        req = c.requirements.get(automatic=True)
        req.note = "Old noisy PDF page listing"
        req.save()
        manual = c.requirements.create(requirement_type="BOND", note="Keep me")
        url = reverse("admin:core_hirfreference_upload")
        self.assertEqual(self.client.post(url, {"action": "refresh_saved"}).status_code, 302)
        admin = get_user_model().objects.create_superuser(username="refresh-admin", password="test")
        self.client.force_login(admin)
        with patch("core.hirf.extract_text", side_effect=[
                ["1.2.3 TEST-C01 (Full mixed-case label) ....... 10"],
                ["1.2.4 TEST-OTHER (Other) ....... 11"]]):
            self.assertRedirects(self.client.post(url, {"action": "refresh_saved"}),
                                 reverse("admin:core_hirfreference_changelist"))
        req.refresh_from_db()
        self.assertEqual(req.note, "1.2.3")
        self.assertEqual(c.requirements.filter(automatic=True).count(), 1)
        self.assertTrue(c.requirements.filter(pk=manual.pk, note="KEEP ME").exists())
        response = self.client.get(reverse("connector_home"), {"connector": c.pk})
        self.assertContains(response, req.note, count=1)
        self.assertContains(response, "TEST-DWG SHT 1 REV A")
        self.assertNotContains(response, "Old noisy PDF page listing")
        self.assertNotContains(response, "Full mixed-case label")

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
        from .ivt import locator_for_connector

        def fixture(offset=0, invalid=False):
            book = Element(NS + "Workbook")
            table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
            for values in [
                ["Solid Id", "Z-coord", "Point Id", "Y-coord", "X-coord"],
                ["IGNORED>Body", "3", " TEST-C01 ", "2", str(1+offset)],
                ["IGNORED>Ring", "5", "test-c01.1", "8", str(7+offset)],
                ["IGNORED>PartBody", "4", "TEST-C01_T.1", "3", str(2+offset)],
                ["IGNORED>Boot", "4", "TEST-C01_v ", "3", str(2+offset)],
                ["IGNORED>Boot", "4", "TEST-C01_V", "3", str(2+offset)],
                ["IGNORED>Jack", "1", "TEST-C01J", "1", "broken"],
                ["IGNORED>Jack", "1", "TEST-C01JK_T.2", "1", "1"],
                ["IGNORED>Jack", "1", "TEST-C01JK_V", "1", "1"],
                ["IGNORED>Plug", "1", "TEST-C01P", "1", "broken" if invalid else "1"],
                ["", "", "", "", ""],
            ]:
                row = SubElement(table, NS + "Row")
                for value in values:
                    SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
            return tostring(book)

        raw = fixture()
        user = get_user_model().objects.create_superuser(username="import-admin", password="test")
        url = reverse("admin:core_connector_import_xml")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(user)
        preview = self.client.post(url, {"action": "upload", "mode": "airplane",
            "xml": SimpleUploadedFile("test.xml", raw)})
        self.assertTrue(preview.context["token"])
        report = preview.context["report"]
        self.assertEqual(report["source_rows"], 9)
        self.assertEqual(len(report["records"]), 2)
        self.assertEqual(next(r for r in report["records"] if r["id"] == "TEST-C01")["component_rows"], 5)
        self.assertContains(preview, "4.000 / 5.000 / 4.000")
        self.assertEqual(report["excluded_ids"], ["TEST-C01J", "TEST-C01JK"])
        self.assertEqual(report["excluded_rows"], 3)
        self.assertContains(preview, "Excluded jack IDs: 2 (3 source rows)")
        self.assertEqual(Connector.objects.count(), 0)
        self.assertEqual(self.client.post(url, {"action": "confirm", "token": preview.context["token"]}).status_code, 302)
        c = Connector.objects.get(connector_id="TEST-C01")
        self.assertEqual(c.xml_source_data["mid"], [4., 5., 4.])
        self.assertEqual((c.sta, c.bl, c.wl), ("4.000", "5.000", "4.000"))
        self.assertEqual(c.mating_part_number, "")
        self.assertEqual(c.drawing_refs.count(), 0)
        self.assertEqual(Connector.objects.count(), 2)
        self.assertFalse(Connector.objects.filter(connector_id__in=report["excluded_ids"]).exists())
        c.requirements.create(requirement_type="TORQUE", note="Keep")
        c.requirements.create(requirement_type="BOND", note="Keep")
        c.drawing_refs.create(dwg="MANUAL-DWG")
        c.notes = "Keep"
        c.mating_part_number = "MANUAL-PART"
        c.sta = "999"
        c.save()
        # Jack and absent records already in the database must not be touched.
        jack = self.create(connector_id="TEST-C01J")
        absent = self.create(connector_id="TEST-ABSENT")
        replace_reference(coordinate_system="boom", drawing="TEST-HIRF", sheet="1",
                          revision="A", filename="test.pdf", raw=b"synthetic", pages=["1.2.3 TEST-C01 (Example label) ........ 10"])
        report = analyze_connector(fixture(offset=10), "boom")
        self.assertFalse(report["errors"])
        self.assertEqual(import_connector(report), {"created": 0, "updated": 2})
        self.assertEqual(import_connector(report), {"created": 0, "updated": 2})
        c.refresh_from_db()
        self.assertEqual(c.coordinate_system, "boom")
        self.assertEqual((c.sta, c.bl, c.wl), boom_coordinates((14., 5., 4.)))
        self.assertEqual(parse_qs(urlsplit(locator_for_connector(c)).query)["coords"], ["14.000000,5.000000,4.000000"])
        self.assertEqual(c.mating_part_number, "MANUAL-PART")
        self.assertEqual(c.drawing_refs.get().dwg, "MANUAL-DWG")
        self.assertEqual(c.notes, "KEEP")
        self.assertEqual(c.requirements.count(), 3)
        self.assertEqual(c.requirements.filter(requirement_type="HIRF", automatic=True).count(), 1)
        self.assertEqual(Connector.objects.count(), 4)
        for unchanged in (jack, absent):
            unchanged.refresh_from_db()
            self.assertEqual(unchanged.coordinate_system, "airplane")
            self.assertEqual((unchanged.sta, unchanged.bl, unchanged.wl), ("1", "2", "3"))
        invalid = analyze_connector(fixture(invalid=True), "airplane")
        self.assertTrue(invalid["errors"])
        with self.assertRaises(ValueError):
            import_connector(invalid)
        self.assertEqual(Connector.objects.count(), 4)

    def test_connector_xml_bounds_and_only_jacks(self):
        from xml.etree.ElementTree import Element, SubElement, tostring
        from .parts_xml_import import NS
        from .connector_xml_import import analyze as analyze_connector, import_records as import_connector
        def raw(ids):
            book = Element(NS + "Workbook")
            table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
            for values in [["Point Id", "X min", "X max", "Y min", "Y max", "Z min", "Z max"]] + [
                [identifier, "0", str(2+i*4), "2", "8", "4", "10"] for i, identifier in enumerate(ids)
            ]:
                row = SubElement(table, NS + "Row")
                for value in values:
                    SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
            return tostring(book)
        report = analyze_connector(raw(["C01", "C01_T"]), "airplane")
        self.assertEqual(report["records"][0]["meta"]["mid"], [3., 5., 7.])
        report = analyze_connector(raw(["C01J", "C01JK_V"]), "boom")
        self.assertEqual(len(report["excluded_ids"]), 2)
        self.assertFalse(report["records"])
        with self.assertRaises(ValueError):
            import_connector(report)



