from xml.etree.ElementTree import Element, SubElement, tostring

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Part, PartInstallation, DrawingReference
from .parts_xml_import import NS, FIELDS, read_rows, analyze, boom_coordinates, source_identity, source_note, source_key, source_metadata


def xml_fixture(invalid=False, part_number="TEST-001", description="Synthetic part"):
    book = Element(NS + "Workbook")
    table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
    data = dict(zip(FIELDS, [part_number, description, "TEST-DWG", "", "", "1", "3", "2", "4", "3", "5"]))
    if invalid:
        data["X min"] = "invalid"
    order = list(reversed(FIELDS))
    for values in [order, [data[k] for k in order], [data[k] for k in order]]:
        row = SubElement(table, NS + "Row")
        for value in values:
            SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
    return SimpleUploadedFile("synthetic.xml", tostring(book), content_type="text/xml")


class XmlImportAdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = get_user_model().objects.create_superuser(username="xmladmin", password="test-password")
        self.client.force_login(self.admin)
        self.url = reverse("admin:core_part_import_xml")

    def tearDown(self):
        cache.clear()

    def upload(self, invalid=False):
        return self.client.post(self.url, {"action": "upload", "xml_file": xml_fixture(invalid)})

    def test_import_button_and_preview_then_commit(self):
        self.assertContains(self.client.get(reverse("admin:core_part_changelist")), "Import XML")
        preview = self.upload()
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.context["can_import"])
        self.assertEqual(preview.context["report"]["duplicates"], 1)
        self.assertEqual(Part.objects.count(), 0)
        self.assertEqual(self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]}).status_code, 302)
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(PartInstallation.objects.count(), 1)
        self.assertEqual(DrawingReference.objects.count(), 1)
        loc = PartInstallation.objects.get()
        self.assertEqual((loc.sta, loc.bl, loc.wl), boom_coordinates((2.0, 3.0, 4.0)))
        self.assertEqual(loc.name, "DEFAULT")
        self.assertEqual(loc.notes, "")
        self.assertEqual(loc.xml_source_data["mid"], [2.0, 3.0, 4.0])
        self.assertTrue(loc.xml_source_id)
        preview = self.upload()
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        self.assertEqual(PartInstallation.objects.count(), 1)
        self.assertEqual(DrawingReference.objects.count(), 1)

    def test_confirmation_requires_coordinate_review(self):
        preview = self.upload()
        self.client.post(self.url, {"action": "confirm", "token": preview.context["token"]})
        self.assertEqual(Part.objects.count(), 0)

    @override_settings(RM_BOOM_CONVERSION_VALIDATED=True)
    def test_validated_conversion_needs_no_per_import_acknowledgement(self):
        preview = self.upload()
        self.assertNotContains(preview, 'name="coordinate_review"')
        self.client.post(self.url, {"action": "confirm", "token": preview.context["token"]})
        loc = PartInstallation.objects.get()
        self.assertEqual(loc.xml_location_status, "Verified XML location")

    def test_repair_legacy_location_in_place(self):
        rec = analyze(xml_fixture().read())["records"][0]
        part = Part.objects.create(part_number=rec["pn"], description="Keep existing description")
        loc = part.installations.create(name=source_identity(rec), notes=source_note(rec) + "\nUser-authored note")
        drawing = loc.drawing_refs.create(dwg="TEST-DWG", sht="7", rev="A")
        manual = part.installations.create(name="Manual location", sta="10", notes="Keep manual note")
        preview = self.upload()
        self.assertEqual(preview.context["location_changes"]["repair"], 1)
        self.assertEqual(preview.context["location_changes"]["new"], 0)
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        loc.refresh_from_db()
        part.refresh_from_db()
        drawing.refresh_from_db()
        manual.refresh_from_db()
        self.assertEqual((loc.sta, loc.bl, loc.wl), tuple(rec["boom"]))
        self.assertEqual(loc.name, "DEFAULT")
        self.assertEqual(loc.notes, "User-authored note")
        self.assertEqual(loc.xml_source_id, source_key(rec))
        self.assertEqual(loc.xml_source_data, source_metadata(rec))
        self.assertEqual(drawing.sht, "7")
        self.assertEqual(drawing.rev, "A")
        self.assertEqual(manual.sta, "10")
        self.assertEqual(manual.notes, "Keep manual note")
        self.assertEqual(part.description, "KEEP EXISTING DESCRIPTION")
        self.assertEqual(part.installations.count(), 2)
        loc.name = "Renamed by mechanic"
        loc.notes = "Mechanic note"
        loc.save()
        preview = self.upload()
        self.assertEqual(preview.context["location_changes"]["unchanged"], 1)
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        loc.refresh_from_db()
        self.assertEqual(loc.name, "Renamed by mechanic")
        self.assertEqual(loc.notes, "Mechanic note")
        self.assertEqual(part.installations.count(), 2)

    def test_existing_coordinate_conflict_blocks_import(self):
        rec = analyze(xml_fixture().read())["records"][0]
        part = Part.objects.create(part_number=rec["pn"], description="Existing")
        loc = part.installations.create(name=source_identity(rec), notes=source_note(rec), sta="123")
        preview = self.upload()
        self.assertFalse(preview.context["can_import"])
        self.assertEqual(preview.context["location_changes"]["conflict"], 1)
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        loc.refresh_from_db()
        self.assertEqual(loc.sta, "123")

    def test_long_part_number_and_description_are_preserved(self):
        pn = "TEST-IDENTIFIER-123456789"
        description = "SYNTHETIC LONG DESCRIPTION " * 5
        preview = self.client.post(self.url, {"action": "upload", "xml_file": xml_fixture(part_number=pn, description=description)})
        self.assertTrue(preview.context["can_import"])
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        part = Part.objects.get(pk=pn)
        self.assertEqual(part.description, description.strip())
        self.assertEqual(part.installations.count(), 1)

    def test_oversized_values_are_reported_without_truncation(self):
        raw = xml_fixture(part_number="Z" * 65).read()
        report = analyze(raw)
        self.assertIn("Part number is 65 characters; maximum is 64.", report["errors"][0])
        raw = xml_fixture(description="Z" * 256).read()
        report = analyze(raw)
        self.assertIn("Part description is 256 characters; maximum is 255.", report["errors"][0])

    def test_invalid_rows_block_import(self):
        preview = self.upload(invalid=True)
        self.assertFalse(preview.context["can_import"])
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": preview.context["token"]})
        self.assertEqual(Part.objects.count(), 0)

    def test_non_superuser_cannot_upload(self):
        user = get_user_model().objects.create_user(username="staff", is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(Part.objects.count(), 0)

    def test_stale_token_cannot_import(self):
        first = self.upload()
        second = self.upload()
        self.assertNotEqual(first.context["token"], second.context["token"])
        self.client.post(self.url, {"action": "confirm", "coordinate_review": "yes", "token": first.context["token"]})
        self.assertEqual(Part.objects.count(), 0)

class MultiWorksheetParserTests(TestCase):
    def workbook(self, headers_per_sheet):
        book = Element(NS + "Workbook")
        values = dict(zip(FIELDS, ["TEST-001", "Synthetic part", "TEST-DWG", "", "", "1", "3", "2", "4", "3", "5"]))
        for i, headers in enumerate(headers_per_sheet):
            sheet = SubElement(book, NS + "Worksheet", {NS + "Name": f"Sheet{i + 1}"})
            table = SubElement(sheet, NS + "Table")
            for cells in [headers, [values.get(key, "") for key in headers]]:
                row = SubElement(table, NS + "Row")
                for value in cells:
                    SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
        return tostring(book)

    def test_selects_complete_sheet_not_first_report(self):
        raw = self.workbook([["Instance Id Path", *FIELDS[:5]], list(reversed(FIELDS))])
        headers, _ = read_rows(raw)
        self.assertEqual(headers, list(reversed(FIELDS)))
        report = analyze(raw)
        self.assertFalse(report["errors"])
        self.assertEqual(report["records"][0]["mid"], (2.0, 3.0, 4.0))

    def test_rejects_two_complete_sheets(self):
        raw = self.workbook([list(FIELDS), list(reversed(FIELDS))])
        with self.assertRaisesRegex(ValueError, "More than one worksheet"):
            read_rows(raw)

    def test_missing_coordinate_columns_remain_unmapped(self):
        raw = self.workbook([list(FIELDS[:5]), ["Other", "Notes"]])
        with self.assertRaisesRegex(ValueError, "Map required field: X min"):
            analyze(raw)

class BoomConversionTests(TestCase):
    def test_origin_and_positive_axes(self):
        self.assertEqual(boom_coordinates((1652.41655, 0, 136.04685)), ("0.000", "0.000", "0.000"))
        self.assertEqual(boom_coordinates((1662.41655, -12.3456, 141.04685)), ("10.822", "-12.346", "2.808"))
        self.assertEqual(boom_coordinates((1652.41655, 1, 146.04685)), ("2.083", "1.000", "9.781"))
