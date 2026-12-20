from xml.etree.ElementTree import Element, SubElement, tostring

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Part, PartInstallation, DrawingReference
from .parts_xml_import import NS, FIELDS


def xml_fixture(invalid=False):
    book = Element(NS + "Workbook")
    table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
    data = dict(zip(FIELDS, ["TEST-001", "Synthetic part", "TEST-DWG", "", "", "1", "3", "2", "4", "3", "5"]))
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
        self.assertEqual(self.client.post(self.url, {"action": "confirm", "token": preview.context["token"]}).status_code, 302)
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(PartInstallation.objects.count(), 1)
        self.assertEqual(DrawingReference.objects.count(), 1)
        loc = PartInstallation.objects.get()
        self.assertEqual((loc.sta, loc.bl, loc.wl), ("", "", ""))
        self.assertIn("2.0, 3.0, 4.0", loc.notes)
        preview = self.upload()
        self.client.post(self.url, {"action": "confirm", "token": preview.context["token"]})
        self.assertEqual(PartInstallation.objects.count(), 1)
        self.assertEqual(DrawingReference.objects.count(), 1)

    def test_invalid_rows_block_import(self):
        preview = self.upload(invalid=True)
        self.assertFalse(preview.context["can_import"])
        self.client.post(self.url, {"action": "confirm", "token": preview.context["token"]})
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
        self.client.post(self.url, {"action": "confirm", "token": first.context["token"]})
        self.assertEqual(Part.objects.count(), 0)
