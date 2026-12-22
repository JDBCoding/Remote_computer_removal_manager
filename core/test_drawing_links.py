from html.parser import HTMLParser
from django.test import TestCase
from django.urls import reverse
from .models import Part, Connector


class DrawingAnchorParser(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.links = []
        self.feed(response.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "rm-drawing-link" in attrs.get("class", "").split():
            self.links.append(attrs)


class DrawingLinkTests(TestCase):
    def assert_drawing_link(self, response, drawing):
        links = [link for link in DrawingAnchorParser(response).links
                 if link.get("href", "").endswith("documentNumber=" + drawing)]
        self.assertTrue(links, drawing)
        for link in links:
            self.assertEqual(link["target"], "_blank")
            self.assertIn("noopener", link["rel"].split())
            self.assertIn("noreferrer", link["rel"].split())

    def test_part_and_connector_drawings_share_link_behavior(self):
        part = Part.objects.create(part_number="TEST-P", description="Synthetic")
        part.installations.create().drawing_refs.create(dwg="TEST-DWG")
        connector = Connector.objects.create(connector_id="TEST-C", coordinate_system="airplane",
                                             sta="1", bl="2", wl="3")
        connector.drawing_refs.create(dwg="TEST-DWG")
        self.assert_drawing_link(self.client.get(reverse("home"), {"part_number": part.pk}), "TEST-DWG")
        self.assert_drawing_link(self.client.get(reverse("connector_home"), {"connector": connector.pk}), "TEST-DWG")

    def test_automatic_hirf_drawing_is_linked(self):
        connector = Connector.objects.create(connector_id="TEST-C", coordinate_system="airplane",
                                             sta="1", bl="2", wl="3", hirf_status="found",
                                             hirf_evidence={"drawing": "TEST-HIRF", "sheet": "1",
                                                            "revision": "A", "entries": [{"section": "1.2.3"}]})
        connector.requirements.create(requirement_type="HIRF", automatic=True, note="1.2.3")
        self.assert_drawing_link(self.client.get(reverse("connector_home"), {"connector": connector.pk}), "TEST-HIRF")
