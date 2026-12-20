from django.test import TestCase
from django.urls import reverse
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement, RemovalPackage

class WorkspaceTests(TestCase):
    def setUp(self):
        self.part = Part.objects.create(part_number="DEMO-001", description="Bracket")
        self.loc = PartInstallation.objects.create(part=self.part, name="LEFT", sta="200", bl="100", wl="300")
        DrawingReference.objects.create(installation=self.loc, dwg="DEMO-DWG", rev="C")
        InstallationRequirement.objects.create(part=self.part, requirement_type="TORQUE", note="Verify authority")
    def data(self):
        return {"job_number":"123456", "parts":[self.part.pk, self.part.pk],
                "operations":["10","11"], "locations":[str(self.loc.pk),str(self.loc.pk)]}
    def test_transfer_and_planning(self):
        response = self.client.post(reverse("workspace"), self.data())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "DEMO-DWG")
        self.assertContains(response, "Please open operations 10, 11")
        self.assertEqual(len(response.context["rows"]), 2)
        response = self.client.post(reverse("planning_request_create"), {**self.data(), "workspace":"1"})
        self.assertContains(response, "Removal Log: 123456")
        self.assertContains(response, "TORQUE")
    def test_transfer_displays_general_note_label(self):
        InstallationRequirement.objects.create(part=self.part, requirement_type="GEN_NOTE", note="Synthetic note")
        response = self.client.post(reverse("workspace"), self.data())
        self.assertEqual(response.status_code, 200)
        self.assertIn({"type": "GENERAL NOTES", "note": "Synthetic note"},
                      response.context["rows"][0]["requirements"])
    def test_duplicate_operations_rejected(self):
        data = self.data(); data["operations"] = ["10","10"]
        self.assertEqual(self.client.post(reverse("workspace"), data).status_code, 400)
        self.assertEqual(self.client.post(reverse("planning_request_create"), {**data,"workspace":"1"}).status_code, 400)
    def test_invalid_location_rejected(self):
        data = self.data(); data["locations"] = ["999999", str(self.loc.pk)]
        self.assertEqual(self.client.post(reverse("workspace"), data).status_code, 400)
    def test_package_preselection(self):
        package = RemovalPackage.objects.create(name="Demo")
        package.parts.add(self.part)
        response = self.client.get(reverse("package_workspace", args=[package.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["initial"], [self.part.pk])
