from django.test import TestCase, SimpleTestCase
from .manual_location import calculate_limits, parse_xyz_extents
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

    def test_pasted_extents(self):
        values = parse_xyz_extents("10.0000, 20.0000, -8.0000, -2.0000, 1.0000, 4.0000")
        self.assertEqual(calculate_limits(values, "airplane", "airplane")[0], ("15.000", "-5.000", "2.500"))
        for bad in ("", "1,2,3", "1,2,3,4,5,6,7", "1,2,3,,5,6", "1,2,3,4,5,NaN"):
            with self.assertRaises(ValueError):
                parse_xyz_extents(bad)


class LocationFormTests(TestCase):
    def test_paste_authoritative_for_all_location_forms(self):
        data = {"xyz_extents": "10,20,-8,-2,1,4", "location_method": "limits",
                "limits_frame": "airplane", "coordinate_system": "airplane"}
        part = Part.objects.create(part_number="PASTE-P", description="Synthetic")
        form = PartInstallationForm(data, instance=PartInstallation(part=part))
        self.assertTrue(form.is_valid(), form.errors)
        loc = form.save()
        self.assertEqual(PartInstallationForm(instance=loc)["xyz_extents"].value(), "10, 20, -8, -2, 1, 4")
        create = CreatePartLocationForm({"location_0_" + key: value for key, value in data.items()}, prefix="location_0")
        self.assertTrue(create.is_valid(), create.errors)
        self.assertEqual(create.cleaned_data["sta"], "15.000")
        connector = ConnectorForm({**data, "connector_id": "PASTE-C"})
        self.assertTrue(connector.is_valid(), connector.errors)
        self.assertEqual(connector.save().wl, "2.500")
        invalid = ConnectorForm({**data, **LIMITS, "xyz_extents": "", "connector_id": "INVALID-C"})
        self.assertFalse(invalid.is_valid())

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
