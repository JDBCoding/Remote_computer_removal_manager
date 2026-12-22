from django.test import SimpleTestCase, TestCase, override_settings
from xml.etree.ElementTree import Element, SubElement, tostring
from django.urls import reverse
from .location_names import directional_names, refresh_location_names
from .models import Part
from .parts_xml_import import NS, FIELDS, analyze, import_records, preview_locations
from .test_xml_import import xml_fixture

class RelativeNamesTests(SimpleTestCase):
    def test_single_two_three_and_four(self):
        self.assertEqual(directional_names([(0,0,0)]), ["DEFAULT"])
        self.assertEqual(directional_names([(10,0,0),(0,0,0)]), ["Aft","Forward"])
        self.assertEqual(directional_names([(0,-2,0),(0,2,0)]), ["Left","Right"])
        self.assertEqual(directional_names([(0,0,1),(0,0,-1)]), ["Upper","Lower"])
        self.assertEqual(directional_names([(10,0,0),(5,0,0),(0,0,0)]), ["Aft","Middle","Forward"])
        self.assertEqual(directional_names([(0,-2,0),(0,2,0),(10,-2,0),(10,2,0)]),
                         ["Forward Left","Forward Right","Aft Left","Aft Right"])
        self.assertEqual(directional_names([(0,0,0),(5,-5,0),(10,0,0),(5,5,0)]),
                         ["Forward","Left","Aft","Right"])

    def test_ambiguity_and_tolerance(self):
        self.assertEqual(directional_names([(0,0,0),(.05,0,0)]), [None,None])
        self.assertEqual(directional_names([(0,0,0),(10,.05,0)]), ["Forward","Aft"])
        self.assertEqual(directional_names([(0,0,0),("bad",0,0)]), [None,None])
        self.assertEqual(directional_names([(0,0,0),("1E999999999",0,0)]), [None,None])


class RelativeLocationWorkflowTests(TestCase):
    def setUp(self):
        self.part = Part.objects.create(part_number="TEST-001", description="Synthetic")
        self.first = self.part.installations.create(sta="10", bl="0", wl="0", notes="Mechanic note")

    def test_manual_save_relabels_both_and_delete_relabels_remaining(self):
        response = self.client.post(reverse("add_install_location", args=[self.part.pk]), {
            "sta":"0", "bl":"0", "wl":"0", "notes":"Second",
            "drawings-TOTAL_FORMS":"0", "drawings-INITIAL_FORMS":"0",
        })
        self.assertEqual(response.status_code,302)
        self.first.refresh_from_db()
        self.assertEqual(self.first.name,"AFT")
        self.assertEqual(self.first.notes,"MECHANIC NOTE")
        second = self.part.installations.get(sta="0")
        self.assertEqual(second.name,"FORWARD")
        second.delete()
        refresh_location_names(self.part)
        self.first.refresh_from_db()
        self.assertEqual(self.first.name,"DEFAULT")

    def test_import_preview_and_commit_include_existing_locations(self):
        self.first.sta, self.first.bl, self.first.wl = "0", "3", "0"
        self.first.save()
        report = analyze(xml_fixture().read())
        preview_locations(report)
        self.assertEqual(report["records"][0]["location_name"], "Forward Upper")
        import_records(report)
        self.first.refresh_from_db()
        self.assertEqual(self.first.name,"AFT LOWER")
        imported = self.part.installations.exclude(pk=self.first.pk).get()
        self.assertEqual(imported.name,"FORWARD UPPER")
        self.assertEqual(imported.notes,"")
        self.assertTrue(imported.xml_source_data["source_verified"])
        self.assertIn("provisional", imported.xml_location_status)
        with override_settings(RM_BOOM_CONVERSION_VALIDATED=True):
            self.assertEqual(imported.xml_location_status,"Verified XML location")
            imported.sta = "1"
            self.assertIn("review needed", imported.xml_location_status)
        import_records(report)
        self.assertEqual(self.part.installations.count(),2)


    def test_home_shows_only_coordinate_review_when_needed(self):
        report = analyze(xml_fixture().read())
        import_records(report)
        url = reverse("home")
        query = {"part_number": self.part.pk}
        with override_settings(RM_BOOM_CONVERSION_VALIDATED=False):
            response = self.client.get(url, query)
            self.assertContains(response, "Coordinates require review.")
            self.assertNotContains(response, "Verified XML source")
        with override_settings(RM_BOOM_CONVERSION_VALIDATED=True):
            response = self.client.get(url, query)
            self.assertNotContains(response, "Coordinates require review.")
            self.assertNotContains(response, "Verified XML location")
            imported = self.part.installations.exclude(pk=self.first.pk).get()
            imported.sta = "1"
            imported.save()
            self.assertContains(self.client.get(url, query), "Coordinates require review.")

    def test_all_imported_locations_are_named_before_confirm_independent_of_order(self):
        book = Element(NS + "Workbook")
        table = SubElement(SubElement(book, NS + "Worksheet"), NS + "Table")
        # New part; two lateral locations at identical synthetic X and Z.
        rows = [list(FIELDS)]
        for y in (5, -5):
            rows.append(["TEST-002","Synthetic","DWG","","","1","3",str(y),str(y),"3","5"])
        for values in rows:
            row = SubElement(table, NS + "Row")
            for value in values:
                SubElement(SubElement(row, NS + "Cell"), NS + "Data").text = value
        report = analyze(tostring(book))
        preview_locations(report)
        self.assertEqual([r["location_name"] for r in report["records"]], ["Right","Left"])
        self.assertFalse(Part.objects.filter(pk="TEST-002").exists())
        import_records(report)
        part = Part.objects.get(pk="TEST-002")
        self.assertEqual(dict(part.installations.values_list("bl","name")), {"5.000":"RIGHT","-5.000":"LEFT"})
        report["records"].reverse()
        import_records(report)
        self.assertEqual(part.installations.count(),2)
        self.assertEqual(dict(part.installations.values_list("bl","name")), {"5.000":"Right","-5.000":"Left"})
