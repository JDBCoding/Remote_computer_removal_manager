from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from .connector_xml_import import import_records as import_connectors
from .models import Connector, Part
from .parts_xml_import import AIRPLANE_VERSION, analyze, import_records
from .test_xml_import import xml_fixture


COORDINATES = ("coordinate_system", "sta", "bl", "wl")


class XMLLocationLockTests(TestCase):
    def setUp(self):
        import_records(analyze(xml_fixture(part_number="TEST-LOCK-P").read(), coordinate_mode="airplane"))
        self.part = Part.objects.get(pk="TEST-LOCK-P")
        self.imported = self.part.installations.get()
        self.manual = self.part.installations.create(name="Manual", coordinate_system="airplane", sta="20", bl="21", wl="22")
        import_connectors({"errors": [], "records": [{"id": "TEST-LOCK-C", "mode": "airplane",
            "coordinates": ("2", "3", "4"),
            "meta": {"mid": [2, 3, 4], "conversion": AIRPLANE_VERSION, "source_verified": True}}]})
        self.connector = Connector.objects.get(connector_id="TEST-LOCK-C")
        self.admin = get_user_model().objects.create_superuser(username="lock-admin", password="test")
        self.part_url = reverse("edit_part", args=[self.part.pk])
        self.connector_url = reverse("connector_edit", args=[self.connector.pk])

    def coordinates(self, obj):
        return tuple(getattr(obj, name) for name in COORDINATES)

    def part_data(self):
        data = {"part_number": self.part.pk, "description": "Edited description", "notes": "Edited notes",
                "form-TOTAL_FORMS": "0", "form-INITIAL_FORMS": "0",
                "install-TOTAL_FORMS": "2", "install-INITIAL_FORMS": "2"}
        for index, location in enumerate((self.imported, self.manual)):
            prefix = f"install-{index}"
            data.update({f"{prefix}-id": str(location.pk), f"{prefix}-part": self.part.pk,
                         f"{prefix}-name": location.name, f"{prefix}-notes": "Updated location note",
                         f"{prefix}-coordinate_system": "boom", f"{prefix}-sta": "100",
                         f"{prefix}-bl": "101", f"{prefix}-wl": "102"})
            drawings = list(location.drawing_refs.all())
            dwg_prefix = f"dwg-{prefix}"
            data.update({f"{dwg_prefix}-TOTAL_FORMS": str(len(drawings)),
                         f"{dwg_prefix}-INITIAL_FORMS": str(len(drawings))})
            for i, drawing in enumerate(drawings):
                data.update({f"{dwg_prefix}-{i}-id": str(drawing.pk),
                             f"{dwg_prefix}-{i}-installation": str(location.pk),
                             f"{dwg_prefix}-{i}-dwg": "EDITED-DWG",
                             f"{dwg_prefix}-{i}-sht": "2", f"{dwg_prefix}-{i}-rev": "B",
                             f"{dwg_prefix}-{i}-note": "Edited drawing note"})
        return data

    def connector_data(self, connector):
        return {"connector_id": connector.connector_id, "mating_part_number": "TEST-PART",
                "coordinate_system": "boom", "sta": "100", "bl": "101", "wl": "102",
                "notes": "Edited connector note",
                "drawings-TOTAL_FORMS": "1", "drawings-INITIAL_FORMS": "0",
                "drawings-0-dwg": "EDITED-DWG",
                "requirements-TOTAL_FORMS": "1", "requirements-INITIAL_FORMS": "0",
                "requirements-0-requirement_type": "BOND", "requirements-0-note": "Edited requirement"}

    def test_mixed_part_locations_lock_individually_and_ignore_forged_post(self):
        before = self.coordinates(self.imported)
        response = self.client.get(self.part_url)
        self.assertContains(response, "Location locked:")
        self.assertContains(response, "IVT Locator:")
        forms = {form.instance.pk: form for form in response.context["installation_formset"]}
        for name in (*COORDINATES, "DELETE"):
            self.assertTrue(forms[self.imported.pk].fields[name].disabled)
            self.assertFalse(forms[self.manual.pk].fields[name].disabled)
        data = self.part_data()
        data["install-0-DELETE"] = "on"
        self.assertEqual(self.client.post(self.part_url, data).status_code, 302)
        self.imported.refresh_from_db()
        self.manual.refresh_from_db()
        self.assertEqual(self.coordinates(self.imported), before)
        self.assertEqual(self.coordinates(self.manual), ("boom", "100", "101", "102"))
        self.assertEqual(self.imported.notes, "Updated location note")
        self.assertTrue(self.imported.drawing_refs.filter(dwg="EDITED-DWG").exists())
        self.assertEqual(self.part.installations.count(), 2)
        self.assertContains(self.client.get(reverse("home"), {"part_number": self.part.pk}), "Locate in IVT")

    def test_admin_can_correct_imported_part_and_connector(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.part_url)
        forms = {form.instance.pk: form for form in response.context["installation_formset"]}
        for name in COORDINATES:
            self.assertFalse(forms[self.imported.pk].fields[name].disabled)
        self.assertEqual(self.client.post(self.part_url, self.part_data()).status_code, 302)
        self.imported.refresh_from_db()
        self.assertEqual(self.coordinates(self.imported), ("boom", "100", "101", "102"))
        self.assertTrue(self.imported.xml_imported)
        response = self.client.get(self.connector_url)
        self.assertContains(response, "administrator correction permitted")
        self.assertEqual(self.client.post(self.connector_url, self.connector_data(self.connector)).status_code, 302)
        self.connector.refresh_from_db()
        self.assertEqual(self.coordinates(self.connector), ("boom", "100", "101", "102"))
        self.assertTrue(self.connector.xml_imported)
        # The restricted Django admin still permits corrections too.
        form = self.client.get(reverse("admin:core_connector_change", args=[self.connector.pk])).context["adminform"].form
        self.assertFalse(form.fields["sta"].disabled)
        self.client.logout()
        self.assertTrue(self.client.get(self.connector_url).context["form"].fields["sta"].disabled)

    def test_mechanic_can_edit_connector_details_but_not_imported_coordinates(self):
        before = self.coordinates(self.connector)
        response = self.client.get(self.connector_url)
        self.assertContains(response, "Location locked:")
        self.assertNotContains(response, "Use accurate STA")
        self.assertTrue(all(response.context["form"].fields[name].disabled for name in COORDINATES))
        self.assertEqual(self.client.post(self.connector_url, self.connector_data(self.connector)).status_code, 302)
        self.connector.refresh_from_db()
        self.assertEqual(self.coordinates(self.connector), before)
        self.assertEqual(self.connector.notes, "Edited connector note")
        self.assertEqual(self.connector.drawing_refs.get().dwg, "EDITED-DWG")
        self.assertEqual(self.connector.requirements.get().note, "Edited requirement")
        self.assertContains(self.client.get(reverse("connector_home"), {"connector": self.connector.pk}), "Locate in IVT")

    def test_manual_connector_and_new_location_remain_editable(self):
        connector = Connector.objects.create(connector_id="TEST-MANUAL", coordinate_system="airplane", sta="1", bl="2", wl="3")
        url = reverse("connector_edit", args=[connector.pk])
        response = self.client.get(url)
        self.assertContains(response, "Use accurate STA")
        self.assertFalse(response.context["form"].fields["sta"].disabled)
        self.assertEqual(self.client.post(url, self.connector_data(connector)).status_code, 302)
        connector.refresh_from_db()
        self.assertEqual(self.coordinates(connector), ("boom", "100", "101", "102"))
        self.assertFalse(connector.xml_imported)
        self.assertContains(self.client.get(reverse("add_install_location", args=[self.part.pk])), "Use accurate STA")
        self.assertContains(self.client.get(reverse("add_part")), "Use accurate STA")
        self.assertContains(self.client.get(reverse("connector_add")), "Use accurate STA")

    def test_legacy_marker_is_preserved_by_data_migration(self):
        legacy = self.part.installations.create(name="XML reference old", notes="Original notes")
        mark = import_module("core.migrations.0013_mark_legacy_xml_locations").mark_legacy_xml_locations
        mark(apps, SimpleNamespace(connection=connection))
        legacy.refresh_from_db()
        self.assertTrue(legacy.xml_imported)
        self.manual.refresh_from_db()
        self.assertFalse(self.manual.xml_imported)
        legacy.name = "New name"
        legacy.notes = "New notes"
        legacy.save()
        self.assertTrue(self.part.installations.get(pk=legacy.pk).xml_imported)
