from html.parser import HTMLParser

from django.test import TestCase
from django.urls import reverse

from .models import Connector, Part
from .parts_xml_import import CONVERSION_VERSION


class AnchorParser(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.anchors = []
        self.feed(response.content.decode())

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.anchors.append(dict(attrs))


class ReferenceNavigationTests(TestCase):
    def assert_new_tab(self, response, href):
        links = [a for a in AnchorParser(response).anchors if a.get("href") == href]
        self.assertTrue(links, href)
        for link in links:
            self.assertEqual(link.get("target"), "_blank")
            self.assertIn("noopener", link.get("rel", "").split())
            self.assertIn("noreferrer", link.get("rel", "").split())

    def test_help_new_tab_and_normal_navigation_same_tab(self):
        response = self.client.get(reverse("home"))
        self.assert_new_tab(response, reverse("how_to_use"))
        links = [a for a in AnchorParser(response).anchors if a.get("href") == reverse("workspace")]
        self.assertTrue(links)
        self.assertTrue(all(not a.get("target") for a in links))

    def test_part_displays_each_stored_coordinate_frame(self):
        part = Part.objects.create(part_number="DEMO-FRAME", description="Synthetic")
        for i, frame in enumerate(("airplane", "boom", "")):
            part.installations.create(name=f"Location {i}", coordinate_system=frame, sta="1", bl="2", wl="3")
        response = self.client.get(reverse("home"), {"part_number": part.pk})
        for label in ("AIRPLANE", "BOOM", "NOT SPECIFIED"):
            self.assertContains(response, f"<div>{label}</div>", html=True)
        self.assert_new_tab(response, reverse("how_to_use") + "#ivt")

    def test_legacy_xml_frame_matches_edit_form(self):
        part = Part.objects.create(part_number="DEMO-LEGACY", description="Synthetic")
        loc = part.installations.create(coordinate_system="", sta="1", bl="2", wl="3",
                                        xml_source_data={"conversion": CONVERSION_VERSION})
        response = self.client.get(reverse("home"), {"part_number": part.pk})
        self.assertContains(response, "<div>BOOM</div>", html=True)
        self.assertNotContains(response, "<div>NOT SPECIFIED</div>", html=True)
        loc.refresh_from_db()
        self.assertEqual(loc.coordinate_system, "")

    def test_connector_coordinate_frame_and_mating_reference(self):
        part = Part.objects.create(part_number="DEMO-MATE", description="Synthetic")
        connector = Connector.objects.create(connector_id="DEMO-C", coordinate_system="airplane",
                                             sta="1", bl="2", wl="3", mating_part_number=part.pk)
        for frame in ("airplane", "boom"):
            Connector.objects.filter(pk=connector.pk).update(coordinate_system=frame)
            response = self.client.get(reverse("connector_home"), {"connector": connector.pk})
            self.assertContains(response, f"<div>{frame.upper()}</div>", html=True)
            self.assert_new_tab(response, reverse("home") + "?part_number=" + part.pk)
        Connector.objects.filter(pk=connector.pk).update(coordinate_system="")
        response = self.client.get(reverse("connector_home"), {"connector": connector.pk})
        self.assertContains(response, "<div>NOT SPECIFIED</div>", html=True)
