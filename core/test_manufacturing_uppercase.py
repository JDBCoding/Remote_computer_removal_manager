from django.test import TestCase

from .models import (Part, Connector, DrawingReference, ConnectorDrawing,
                     InstallationRequirement, ConnectorRequirement, RemovalPackage,
                     PlanningRequest, DataCollectTemplate)


class ManufacturingUppercaseTests(TestCase):
    def test_part_and_location_save(self):
        part = Part.objects.create(part_number="demo-a", description="mixed case",
                                   notes="note https://example.org/CaseSensitive")
        loc = part.installations.create(name="left", notes="location note",
                                        coordinate_system="boom",
                                        xml_source_data={"conversion": "KeepCase"})
        drawing = DrawingReference.objects.create(installation=loc, dwg="dwg-a",
                                                   sht="a", rev="b", note="drawing note")
        req = InstallationRequirement.objects.create(part=part, requirement_type="BOND",
                                                      note="fl19: bond")
        for obj in (part, loc, drawing, req):
            obj.refresh_from_db()
        self.assertEqual(part.pk, "DEMO-A")
        self.assertEqual(part.description, "MIXED CASE")
        self.assertEqual(part.notes, "NOTE https://example.org/CaseSensitive")
        self.assertEqual(loc.name, "LEFT")
        self.assertEqual(loc.notes, "LOCATION NOTE")
        self.assertEqual(loc.coordinate_system, "boom")
        self.assertEqual(loc.xml_source_data, {"conversion": "KeepCase"})
        self.assertEqual((drawing.dwg, drawing.sht, drawing.rev, drawing.note),
                         ("DWG-A", "A", "B", "DRAWING NOTE"))
        self.assertEqual(req.note, "FL19: BOND")

    def test_connector_edit_and_other_manufacturing_records(self):
        c = Connector.objects.create(connector_id="demo-c", mating_part_number="demo-a",
                                     coordinate_system="airplane", sta="1", bl="2", wl="3")
        c.notes = "mixed note"
        c.save(update_fields=["notes"])
        c.refresh_from_db()
        self.assertEqual((c.connector_id, c.mating_part_number, c.notes),
                         ("DEMO-C", "DEMO-A", "MIXED NOTE"))
        self.assertEqual(c.coordinate_system, "airplane")
        self.assertEqual(ConnectorDrawing.objects.create(connector=c, dwg="demo-d").dwg, "DEMO-D")
        self.assertEqual(ConnectorRequirement.objects.create(connector=c, requirement_type="BOND",
                                                              note="fl2").note, "FL2")
        self.assertEqual(RemovalPackage.objects.create(name="demo package").name, "DEMO PACKAGE")
        self.assertEqual(PlanningRequest.objects.create(job_number="abc", notes="test").notes, "TEST")
        self.assertEqual(DataCollectTemplate.objects.create(requirement_type="BOND",
                                                            field_labels="first field").labels, ["FIRST FIELD"])
