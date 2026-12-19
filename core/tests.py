from django.test import TestCase
from django.urls import reverse
from core.models import Part, InstallationRequirement


class PartWorkflowTests(TestCase):
    def setUp(self):
        self.part = Part.objects.create(part_number="TEST-001", description="Synthetic part")
        self.location = self.part.ensure_default_installation()

    def test_default_location_is_idempotent(self):
        self.assertEqual(self.location.pk, self.part.ensure_default_installation().pk)
        self.assertEqual(self.part.installations.count(), 1)

    def test_get_does_not_create_location(self):
        response = self.client.get(reverse("add_install_location", args=[self.part.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self.part.installations.count(), 1)

    def test_get_does_not_delete_requirement(self):
        req = InstallationRequirement.objects.create(part=self.part, requirement_type="TORQUE")
        url = reverse("edit_requirements", args=[self.part.pk])
        self.client.get(url, {"delete": req.pk})
        self.assertTrue(InstallationRequirement.objects.filter(pk=req.pk).exists())

    def test_planning_rejects_empty_selection(self):
        response = self.client.post(reverse("planning_request_create"), {})
        self.assertEqual(response.status_code, 400)

    def test_edit_form_disables_primary_key(self):
        from core.forms import PartForm
        form = PartForm(instance=self.part)
        self.assertTrue(form.fields["part_number"].disabled)
