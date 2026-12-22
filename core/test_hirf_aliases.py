from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .hirf import identifier_variants, index_pages, lookup_identifier, replace_reference, sync_hirf
from .models import Connector


class HirfAliasTests(SimpleTestCase):
    def test_optional_zero_both_directions_and_suffix(self):
        self.assertEqual(identifier_variants(" d9876q "), ("D9876Q", "D09876Q"))
        self.assertEqual(identifier_variants("D09876Q"), ("D09876Q", "D9876Q"))
        self.assertEqual(identifier_variants("TEST-C01"), ("TEST-C01",))
        self.assertEqual(identifier_variants("D009876Q"), ("D009876Q",))

    def test_exact_heading_only_and_deduplicate_sections(self):
        pages = [
            "1.2.3 D09876Q (Synthetic) ....... 10",
            "1.2.3 D9876Q (Synthetic) ....... 10",
            "1.2.4 D9876Q (Synthetic) ....... 11",
            "1.2.5 D09876QX (Different) ....... 12",
            "1.2.6 D1111Q (Mates with D9876Q) ....... 13",
        ]
        matches, entries = lookup_identifier("D9876Q", pages, index_pages(pages))
        self.assertEqual([e["section"] for e in entries], ["1.2.3", "1.2.4"])
        self.assertEqual(entries[0]["pages"], [1, 2])
        self.assertEqual(entries[0]["matched_identifiers"], ["D9876Q", "D09876Q"])
        self.assertNotIn(4, matches)


class HirfAliasWorkflowTests(TestCase):
    def test_preview_save_refresh_and_cross_document_review(self):
        connector = Connector.objects.create(connector_id="D9876Q", coordinate_system="airplane",
                                             sta="1", bl="2", wl="3")
        params = dict(drawing="TEST-DWG", sheet="1", revision="A",
                      filename="test.pdf", raw=b"synthetic")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.3 D09876Q (Synthetic) ....... 10"])
        replace_reference(**params, coordinate_system="boom",
                          pages=["1.2.4 D1111Q (Different) ....... 11"])
        connector.refresh_from_db()
        self.assertEqual(connector.hirf_status, "found")
        self.assertEqual(connector.requirements.get(automatic=True).note, "1.2.3")
        response = self.client.get(reverse("connector_hirf_preview"),
                                   {"connector_id": "D9876Q", "coordinate_system": "airplane"})
        self.assertEqual(response.json()["references"]["airplane"]["state"], "matched")
        sync_hirf(connector)
        self.assertEqual(connector.requirements.filter(automatic=True).count(), 1)
        replace_reference(**params, coordinate_system="boom",
                          pages=["1.2.4 D9876Q (Synthetic) ....... 11"])
        connector.refresh_from_db()
        self.assertEqual(connector.hirf_status, "review")
        self.assertEqual(connector.hirf_evidence["review_reason"], "both_documents")
        self.assertEqual(connector.connector_id, "D9876Q")
        self.assertEqual(connector.coordinate_system, "airplane")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.5 D1111Q (Different) ....... 12"])
        connector.refresh_from_db()
        self.assertEqual(connector.hirf_evidence["review_reason"], "classification_mismatch")
