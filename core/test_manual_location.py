from django.test import TestCase, SimpleTestCase
from .manual_location import calculate_limits
from .forms import PartInstallationForm, CreatePartLocationForm
from .connector_forms import ConnectorForm
from .models import Part, PartInstallation, Connector

LIMITS = dict(sta_min="10", sta_max="20", bl_min="-8", bl_max="-2", wl_min="1", wl_max="4")

class LimitsTests(SimpleTestCase):
    def test_midpoint_and_conversion(self):
        point, meta = calculate_limits(LIMITS, "airplane", "airplane")
        self.assertEqual(point, ("15.000", "-5.000", "2.500"))
        self.assertEqual(meta["limits"]["bl_min"], "-8")
        from .parts_xml_import import boom_coordinates
        self.assertEqual(calculate_limits(LIMITS, "airplane", "boom")[0], boom_coordinates((15,-5,2.5)))
        self.assertEqual(calculate_limits(LIMITS, "boom", "boom")[0], point)
        for values in ({**LIMITS, "sta_min": "21"}, {**LIMITS, "bl_min": "NaN"}, {**LIMITS, "wl_max": ""}):
            with self.assertRaises(ValueError):
                calculate_limits(values, "airplane", "airplane")

class LocationFormTests(TestCase):
    def test_both_forms_save_and_reopen(self):
        data = {**LIMITS, "location_method": "limits", "limits_frame": "airplane", "coordinate_system": "airplane"}
        part = Part.objects.create(part_number="TEST-P", description="Synthetic")
        form = PartInstallationForm(data, instance=PartInstallation(part=part))
        self.assertTrue(form.is_valid(), form.errors)
        loc = form.save()
        self.assertEqual(loc.location_source, "IVT CALCULATED")
        self.assertEqual(loc.sta, "15.000")
        self.assertEqual(PartInstallationForm(instance=loc)["sta_min"].value(), "10")
        connector_form = ConnectorForm({**data, "connector_id": "TEST-C"})
        self.assertTrue(connector_form.is_valid(), connector_form.errors)
        connector = connector_form.save()
        self.assertEqual(connector.location_source, "IVT CALCULATED")
        direct = ConnectorForm({"connector_id": "TEST-C", "coordinate_system": "airplane",
                                "sta": "1", "bl": "2", "wl": "3", "location_method": "direct"}, instance=connector)
        self.assertTrue(direct.is_valid(), direct.errors)
        self.assertEqual(direct.save().ivt_limits_data, {})
        locked = PartInstallation(part=part, xml_source_data={"source_verified": True}, sta="1", bl="2", wl="3")
        form = PartInstallationForm(data, instance=locked)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["sta"], "1")
