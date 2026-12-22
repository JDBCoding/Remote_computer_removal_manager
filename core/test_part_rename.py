from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TransactionTestCase
from django.urls import reverse

from .forms import PartEditForm
from .models import (Part, PartInstallation, DrawingReference, InstallationRequirement,
                     PlanningRequest, PlanningRequestItem, RemovalPackage, RemovalPackageMember,
                     RemovalPackageRevision)
from .parts_xml_import import analyze, import_records
from .test_xml_import import xml_fixture


class PartRenameTests(TransactionTestCase):
    def setUp(self):
        self.old = "CA-TEST-001"
        self.new = "TEST-001"
        import_records(analyze(xml_fixture(part_number=self.old).read(), coordinate_mode="airplane"))
        self.part = Part.objects.get(pk=self.old)
        self.uuid = self.part.id
        self.loc = self.part.installations.get()
        self.dwg = self.loc.drawing_refs.get()
        self.second = self.part.installations.create(name="Second", sta="2.000", bl="9.000", wl="4.000")
        self.second_dwg = self.second.drawing_refs.create(dwg="OTHER-DWG", sht="2", rev="A")
        self.req = self.part.requirements.create(requirement_type="TORQUE", note="Keep req")
        self.planning = PlanningRequest.objects.create(job_number="TEST")
        self.planning.parts.add(self.part)
        self.item = PlanningRequestItem.objects.create(planning_request=self.planning, part=self.part, operation="010")
        self.package = RemovalPackage.objects.create(name="Synthetic package")
        self.member = RemovalPackageMember.objects.create(package=self.package, part=self.part)
        self.revision = RemovalPackageRevision.objects.create(
            package=self.package, number=1, name=self.package.name, part_numbers=[self.old])
        self.url = reverse("edit_part", args=[self.old])

    def post_data(self, number):
        data = {
            "part_number": number,
            "description": "Edited description",
            "notes": "Edited notes",
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1",
            "form-0-id": str(self.req.pk), "form-0-part": self.old,
            "form-0-requirement_type": self.req.requirement_type, "form-0-note": self.req.note,
            "install-TOTAL_FORMS": "2", "install-INITIAL_FORMS": "2",
        }
        for index, (loc, dwg) in enumerate(((self.loc, self.dwg), (self.second, self.second_dwg))):
            prefix = f"install-{index}"
            data.update({f"{prefix}-id": str(loc.pk), f"{prefix}-part": self.old,
                         **{f"{prefix}-{name}": getattr(loc, name) for name in ("name", "sta", "bl", "wl", "notes")}})
            prefix = f"dwg-{prefix}"
            data.update({f"{prefix}-TOTAL_FORMS": "1", f"{prefix}-INITIAL_FORMS": "1",
                         f"{prefix}-0-id": str(dwg.pk), f"{prefix}-0-installation": str(loc.pk),
                         **{f"{prefix}-0-{name}": getattr(dwg, name) for name in ("dwg", "sht", "rev", "note")}})
        return data

    def assert_references(self, number):
        part = Part.objects.get(pk=number)
        self.assertEqual(part.id, self.uuid)
        self.assertCountEqual(part.installations.values_list("pk", flat=True), [self.loc.pk, self.second.pk])
        loc = PartInstallation.objects.get(pk=self.loc.pk)
        self.assertEqual(loc.xml_source_id, self.loc.xml_source_id)
        self.assertEqual(loc.xml_source_data, self.loc.xml_source_data)
        self.assertEqual((loc.sta, loc.bl, loc.wl), (self.loc.sta, self.loc.bl, self.loc.wl))
        self.assertEqual(DrawingReference.objects.get(pk=self.dwg.pk).installation_id, self.loc.pk)
        self.assertEqual(DrawingReference.objects.get(pk=self.second_dwg.pk).installation_id, self.second.pk)
        self.assertEqual(InstallationRequirement.objects.get(pk=self.req.pk).part_id, number)
        self.assertEqual(self.req.note, part.requirements.get().note)
        self.assertEqual(self.planning.parts.get().pk, number)
        self.assertEqual(PlanningRequestItem.objects.get(pk=self.item.pk).part_id, number)
        self.assertEqual(self.package.parts.get().pk, number)
        self.assertEqual(RemovalPackageMember.objects.get(pk=self.member.pk).part_id, number)
        self.revision.refresh_from_db()
        self.assertEqual(self.revision.part_numbers, [self.old])

    def test_edit_form_enables_number_but_does_not_mutate_primary_key(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["part_form"].fields["part_number"].disabled)
        self.assertEqual(response.context["part_form"].initial["part_number"], self.old)
        form = PartEditForm(self.post_data(self.new), instance=self.part)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).pk, self.old)

    def test_rename_imported_part_preserves_all_live_references_and_commits(self):
        response = self.client.post(self.url, self.post_data("  test-001  "))
        self.assertRedirects(response, reverse("home") + "?part_number=TEST-001")
        self.assertFalse(Part.objects.filter(pk=self.old).exists())
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(Part.objects.get(pk=self.new).description, "EDITED DESCRIPTION")
        self.assertEqual(Part.objects.get(pk=self.new).notes, "EDITED NOTES")
        self.assert_references(self.new)
        self.assertEqual(self.client.get(reverse("edit_part", args=[self.new])).status_code, 200)

    def test_rename_can_save_related_edits_and_redirect_to_add_location(self):
        data = self.post_data(self.new)
        data.update({
            "form-TOTAL_FORMS": "2", "form-1-requirement_type": "SEAL", "form-1-note": "New req",
            "form-1-part": self.old, "dwg-install-0-TOTAL_FORMS": "2",
            "dwg-install-0-1-dwg": "NEW-DWG", "dwg-install-0-1-installation": str(self.loc.pk),
            "add_location": "1",
        })
        response = self.client.post(self.url, data)
        self.assertRedirects(response, reverse("add_install_location", args=[self.new]))
        part = Part.objects.get(pk=self.new)
        self.assertEqual(part.requirements.get(requirement_type="SEAL").note, "NEW REQ")
        self.assertTrue(part.installations.get(pk=self.loc.pk).drawing_refs.filter(dwg="NEW-DWG").exists())
        self.assertFalse(Part.objects.filter(pk=self.old).exists())

    def test_missing_and_unroutable_new_number_are_rejected(self):
        for number in ("", "BAD/NUMBER", "X" * 65):
            with self.subTest(number=number):
                response = self.client.post(self.url, self.post_data(number))
                self.assertTrue(response.context["part_form"].errors["part_number"])
                self.assertEqual(Part.objects.count(), 1)
                self.assert_references(self.old)

    def test_duplicate_is_rejected_without_saving_other_edits(self):
        existing = Part.objects.create(part_number=self.new, description="Other")
        response = self.client.post(self.url, self.post_data("test-001"))
        self.assertContains(response, "This part number already exists.")
        self.assertEqual(Part.objects.get(pk=self.old).description, self.part.description)
        self.assertEqual(Part.objects.get(pk=self.new).id, existing.id)
        self.assert_references(self.old)

    def test_invalid_related_form_blocks_rename(self):
        data = self.post_data(self.new)
        data["form-0-requirement_type"] = "INVALID"
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Part.objects.filter(pk=self.new).exists())
        self.assert_references(self.old)

    def test_integrity_failure_rolls_back_entire_edit(self):
        with patch("core.views.connection.check_constraints", side_effect=IntegrityError("Synthetic failure")):
            response = self.client.post(self.url, self.post_data(self.new))
        self.assertContains(response, "No changes were saved.")
        self.assertFalse(Part.objects.filter(pk=self.new).exists())
        self.assertEqual(Part.objects.get(pk=self.old).description, self.part.description)
        self.assert_references(self.old)

    def test_unchanged_number_still_saves(self):
        response = self.client.post(self.url, self.post_data(self.old))
        self.assertRedirects(response, reverse("home") + "?part_number=" + self.old)
        self.assertEqual(Part.objects.get(pk=self.old).description, "EDITED DESCRIPTION")
        self.assert_references(self.old)

    def test_admin_links_to_safe_edit_instead_of_mutating_primary_key(self):
        admin = get_user_model().objects.create_superuser(username="rename-admin", password="test-password")
        self.client.force_login(admin)
        response = self.client.get(reverse("admin:core_part_change", args=[self.old]))
        self.assertContains(response, "Edit part number safely")
        self.assertContains(response, self.url)
        self.assertNotIn("part_number", response.context["adminform"].form.fields)
        add = self.client.get(reverse("admin:core_part_add"))
        self.assertIn("part_number", add.context["adminform"].form.fields)
