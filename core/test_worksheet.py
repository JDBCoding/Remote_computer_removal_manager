from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import Connector, DataCollectTemplate, Part
from .removal_refs import connector_token


class InstallationWorksheetTests(TestCase):
    def setUp(self):
        DataCollectTemplate.objects.all().delete()
        part = Part.objects.create(part_number="DEMO-PART", description="Synthetic part")
        self.part = part
        self.left = part.installations.create(name="LEFT", sta="1", bl="-2", wl="3")
        self.right = part.installations.create(name="RIGHT", sta="1", bl="2", wl="3")
        self.left.drawing_refs.create(dwg="DEMO-DRAWING", sht="1", rev="A")
        self.right.drawing_refs.create(dwg="DEMO-DRAWING", sht="2", rev="A")
        part.requirements.create(requirement_type="BOND", note="Synthetic note one")
        part.requirements.create(requirement_type="BOND", note="Synthetic note two")
        part.requirements.create(requirement_type="SEAL", note="Synthetic seal note")

        self.connector = Connector.objects.create(
            connector_id="DEMO-CONNECTOR", mating_part_number=part.pk,
            coordinate_system="airplane", sta="4", bl="5", wl="6",
        )
        self.connector.requirements.create(requirement_type="BOND", note="Synthetic connector note")

        self.data = {
            "job_number": "TEST-123",
            "parts": [connector_token(self.connector), part.pk, part.pk],
            "operations": ["30", "10", "20"],
            "locations": [str(self.connector.pk), str(self.left.pk), str(self.right.pk)],
        }

    def preview(self, **changes):
        return self.client.post(reverse("workspace"), {**self.data, **changes, "output": "worksheet"})

    def test_transfer_has_separate_print_form_and_preserves_locations(self):
        response = self.client.post(reverse("workspace"), self.data)
        self.assertContains(response, "Print Installation Worksheet")
        self.assertContains(response, 'name="locations" value="%s"' % self.right.pk)
        self.assertContains(response, "Submit to Planning")
        self.assertContains(response, 'id="copy-qa"')

    def test_mixed_print_uses_selected_locations_order_and_all_requirement_instances(self):
        DataCollectTemplate.objects.create(
            requirement_type="BOND", active=True, format_reference="Synthetic test format",
            field_labels="First example field\n\nSecond example field",
        )
        response = self.preview()
        self.assertTemplateUsed(response, "core/installation_worksheet.html")
        self.assertEqual(response["Cache-Control"], "no-store")
        rows = response.context["rows"]
        self.assertEqual([row["op"] for row in rows], ["10", "20", "30"])
        self.assertEqual([row["location"] for row in rows], ["LEFT", "RIGHT", "Connector location"])
        self.assertEqual([len(row["requirements"]) for row in rows], [3, 3, 1])
        self.assertContains(response, "SYNTHETIC NOTE ONE", count=2)
        self.assertContains(response, "SYNTHETIC NOTE TWO", count=2)
        self.assertContains(response, "SYNTHETIC CONNECTOR NOTE", count=1)
        self.assertContains(response, "FIRST EXAMPLE FIELD", count=5)
        self.assertContains(response, "SECOND EXAMPLE FIELD", count=5)
        self.assertEqual(response.context["missing_formats"], ["SEAL"])
        self.assertContains(response, "Incomplete worksheet.")
        self.assertContains(response, "Print / Save as PDF")
        self.assertNotContains(response, "DEMO-DRAWING")
        self.assertNotContains(response, "Drawing authority")
        self.assertNotContains(response, "Butt Line (BL)")
        self.assertNotContains(response, "<strong>Operations:</strong>")
        self.assertNotContains(response, "Removal log: TEST-123")
        self.assertContains(response, "Reference only")
        self.assertContains(response, ">LEFT</p>")
        self.assertContains(response, ">RIGHT</p>")

    def test_drafts_do_not_invent_or_display_fields(self):
        DataCollectTemplate.objects.create(
            requirement_type="BOND", active=False, field_labels="Unreviewed field",
        )
        res = self.preview()
        self.assertNotContains(res, "UNREVIEWED FIELD")
        self.assertContains(res, "Data collect format not configured")
        self.assertEqual(res.context["missing_formats"], ["BOND", "SEAL"])

    def test_excluded_types_keep_notes_without_missing_warning(self):
        self.part.requirements.all().delete()
        self.connector.requirements.all().delete()
        self.part.requirements.create(requirement_type="RETEST", note="Retest reference note")
        DataCollectTemplate.objects.create(requirement_type="RETEST", active=False, field_labels="Test drawing")
        response = self.preview()
        self.assertContains(response, "RETEST REFERENCE NOTE", count=2)
        self.assertNotContains(response, "Test drawing")
        self.assertEqual(response.context["missing_formats"], [])
        DataCollectTemplate.objects.filter(requirement_type="RETEST").update(active=True, format_reference="Synthetic")
        self.assertContains(self.preview(), "Test drawing", count=2)

    def test_hirf_reference_only_for_resolved_automatic_match(self):
        self.connector.requirements.create(requirement_type="HIRF", note="Synthetic HIRF", automatic=True)
        DataCollectTemplate.objects.create(requirement_type="HIRF", active=True, format_reference="Synthetic", field_labels="PASS/FAIL")
        self.connector.hirf_status = "found"
        self.connector.hirf_evidence = {"drawing": "TEST-REFERENCE", "sheet": "1", "revision": "A", "entries": [{"section": "1.2.3", "label": "Synthetic heading"}]}
        self.connector.save(update_fields=["hirf_status", "hirf_evidence"])
        response = self.preview()
        self.assertContains(response, "TEST-REFERENCE")
        self.assertContains(response, "1.2.3")
        self.connector.hirf_status = "review"
        self.connector.save(update_fields=["hirf_status"])
        response = self.preview()
        self.assertNotContains(response, "TEST-REFERENCE")
        self.assertContains(response, "HIRF reference requires review")

    def test_double_hit_shows_both_reference_candidates(self):
        from .hirf import replace_reference

        params = dict(sheet="1", revision="A", filename="test.pdf", raw=b"synthetic")
        replace_reference(**params, coordinate_system="airplane", drawing="TEST-AIRPLANE",
                          pages=["1.2.3 DEMO-CONNECTOR (Synthetic) ....... 10"])
        replace_reference(**params, coordinate_system="boom", drawing="TEST-BOOM",
                          pages=["1.2.4 DEMO-CONNECTOR (Synthetic) ....... 11"])
        DataCollectTemplate.objects.create(requirement_type="HIRF", active=True,
                                           format_reference="Synthetic", field_labels="PASS/FAIL")
        response = self.preview()
        self.assertContains(response, "TEST-AIRPLANE")
        self.assertContains(response, "TEST-BOOM")
        self.assertContains(response, "1.2.3")
        self.assertContains(response, "1.2.4")
        self.assertNotContains(response, "HIRF reference requires review")
        self.assertContains(response, "PASS/FAIL", count=1)

    def test_no_requirements_is_not_a_complete_worksheet(self):
        self.part.requirements.all().delete()
        response = self.preview()
        self.assertEqual(response.context["no_requirements"], 2)
        self.assertContains(response, "No installation requirements recorded.", count=2)

    def test_validation_applies_to_print_request(self):
        self.assertEqual(self.preview(operations=["10", "10", "30"]).status_code, 400)
        self.assertEqual(self.preview(locations=["999", str(self.left.pk), str(self.right.pk)]).status_code, 400)
        self.assertEqual(self.preview(parts=["unknown", self.part.pk, self.part.pk]).status_code, 400)

    def test_notes_and_labels_are_escaped(self):
        self.part.requirements.create(requirement_type="GEN_NOTE", note="<script>example</script>")
        DataCollectTemplate.objects.create(
            requirement_type="GEN_NOTE", active=True, format_reference="Synthetic",
            field_labels="<img src=x onerror=example()>",
        )
        response = self.preview()
        self.assertContains(response, "&lt;SCRIPT&gt;EXAMPLE&lt;/SCRIPT&gt;")
        self.assertContains(response, "&lt;IMG SRC=X ONERROR=EXAMPLE()&gt;")
        self.assertNotContains(response, "<script>example</script>")

    def test_format_requires_reference_and_fields_or_explicit_note_only(self):
        template = DataCollectTemplate(requirement_type="GEN_NOTE", active=True)
        with self.assertRaises(ValidationError):
            template.full_clean()
        template.format_reference = "Synthetic"
        template.note_only = True
        template.full_clean()
        template.field_labels = "A"
        with self.assertRaises(ValidationError):
            template.full_clean()
        template.note_only = False
        template.full_clean()

    def test_admin_controls_are_superuser_only(self):
        url = reverse("admin:core_datacollecttemplate_add")
        user = get_user_model().objects.create_user(username="staff", is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_superuser(username="admin"))
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {
            "requirement_type": "BOND", "active": "on",
            "format_reference": "", "field_labels": "", "_save": "Save",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(DataCollectTemplate.objects.exists())
        response = self.client.post(url, {
            "requirement_type": "BOND", "active": "on",
            "format_reference": "Synthetic", "field_labels": "Label one\nLabel two", "_save": "Save",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(DataCollectTemplate.objects.get().labels, ["LABEL ONE", "LABEL TWO"])

    def test_help_documents_print_and_admin_templates(self):
        response = self.client.get(reverse("how_to_use"))
        self.assertContains(response, "Print Installation Worksheet")
        self.assertContains(response, "data collect templates")
        self.assertNotContains(response, reverse("admin:core_datacollecttemplate_changelist"))
        self.client.force_login(get_user_model().objects.create_superuser(username="help"))
        self.assertContains(self.client.get(reverse("how_to_use")),
                            reverse("admin:core_datacollecttemplate_changelist"))
