from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .hirf import identifier_variants, index_pages, lookup_identifier, replace_reference, sync_hirf, prefix_ambiguity
from .models import Connector


class HirfAliasTests(SimpleTestCase):
    def test_optional_zero_both_directions_and_suffix(self):
        self.assertEqual(identifier_variants(" d9876q "), ("D9876Q", "D09876Q", "DM9876Q", "DM09876Q"))
        self.assertEqual(identifier_variants("D09876Q"), ("D09876Q", "D9876Q", "DM09876Q", "DM9876Q"))
        self.assertEqual(identifier_variants("TEST-C01"), ("TEST-C01",))
        self.assertEqual(identifier_variants("D009876Q"), ("D009876Q", "DM009876Q"))

    def test_dm_prefix_both_directions(self):
        self.assertEqual(identifier_variants("DM9876Q"),
                         ("DM9876Q", "DM09876Q", "D9876Q", "D09876Q"))
        pages = ["1.2.3 DM9876Q (Synthetic) ....... 10",
                 "1.2.3 D9876Q (Synthetic) ....... 10",
                 "1.2.4 DM9876QX (Different) ....... 11",
                 "1.2.5 D1111Q (Mates with DM9876Q) ....... 12"]
        for identifier in ("D9876Q", "DM9876Q"):
            _, entries = lookup_identifier(identifier, pages, index_pages(pages))
            self.assertEqual([e["section"] for e in entries], ["1.2.3"])
            self.assertFalse(prefix_ambiguity(entries))
        pages.append("1.2.6 DM9876Q (Different section) ....... 13")
        _, entries = lookup_identifier("D9876Q", pages, index_pages(pages))
        self.assertTrue(prefix_ambiguity(entries))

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
        self.assertEqual(connector.hirf_status, "found")
        self.assertTrue(connector.hirf_evidence["both_documents"])
        self.assertNotIn("review_reason", connector.hirf_evidence)
        req = connector.requirements.get(automatic=True)
        self.assertIn("AIRPLANE:", req.note)
        self.assertIn("BOOM:", req.note)
        detail = self.client.get(reverse("connector_home"), {"connector": str(connector.pk)})
        self.assertContains(detail, "Airplane:")
        self.assertContains(detail, "Boom:")
        self.assertContains(detail, "1.2.3")
        self.assertContains(detail, "1.2.4")
        self.assertNotContains(detail, "Administrator review required.")
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser("test-admin", password="test-password"))
        admin_detail = self.client.get(reverse("admin:core_connector_change", args=[connector.pk]))
        self.assertContains(admin_detail, "HIRF reference results")
        self.assertContains(admin_detail, "1.2.3")
        self.assertContains(admin_detail, "1.2.4")
        self.assertEqual(connector.connector_id, "D9876Q")
        self.assertEqual(connector.coordinate_system, "airplane")
        replace_reference(**params, coordinate_system="airplane",
                          pages=["1.2.5 D1111Q (Different) ....... 12"])
        connector.refresh_from_db()
        self.assertEqual(connector.hirf_evidence["review_reason"], "classification_mismatch")


    def test_bulk_revalidation_corrects_existing_connectors_and_flags_conflicts(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from types import SimpleNamespace
        from .models import HIRFReference

        for category, pages in (
            ("airplane", ["1.2.3 DM9876Q (Synthetic) ....... 10",
                          "1.2.4 D4321A (Synthetic) ....... 11",
                          "1.2.5 D2222A (Synthetic) ....... 12",
                          "1.2.6 DM2222A (Synthetic) ....... 13"]),
            ("boom", ["1.2.7 DM4321A (Synthetic) ....... 14",
                      "1.2.8 D3333A (Synthetic) ....... 15"]),
        ):
            HIRFReference.objects.create(coordinate_system=category, drawing="TEST",
                sheet="1", revision="A", filename="test.pdf", digest="synthetic",
                pdf_data=b"synthetic", pages=pages)
        cases = [("D9876Q", "found"), ("DM4321A", "found"),
                 ("D2222A", "review"), ("DM3333A", "review"),
                 ("D9876QX", "not_confirmed")]
        for identifier, _ in cases:
            Connector.objects.create(connector_id=identifier, coordinate_system="airplane",
                sta="1", bl="2", wl="3", hirf_status="not_confirmed")
        revalidate = import_module("core.migrations.0018_revalidate_hirf_prefixes").revalidate_prefixes
        for _ in range(2):
            revalidate(apps, SimpleNamespace(connection=connection))
        for identifier, status in cases:
            connector = Connector.objects.get(connector_id=identifier)
            self.assertEqual(connector.hirf_status, status)
            self.assertEqual(connector.coordinate_system, "airplane")
        connector = Connector.objects.get(connector_id="D9876Q")
        self.assertEqual(connector.requirements.get(automatic=True).note, "1.2.3")
        both = Connector.objects.get(connector_id="DM4321A")
        self.assertTrue(both.hirf_evidence["both_documents"])
        self.assertNotIn("review_reason", both.hirf_evidence)
        # Recreate an old persisted review flag and verify the new migration resolves it.
        both.hirf_evidence["review_reason"] = "both_documents"
        both.hirf_status = "review"
        both.save(update_fields=["hirf_status", "hirf_evidence"])
        migrate = import_module("core.migrations.0019_revalidate_hirf_double_hits").revalidate_double_hits
        migrate(apps, SimpleNamespace(connection=connection))
        both.refresh_from_db()
        self.assertEqual(both.hirf_status, "found")
        self.assertNotIn("review_reason", both.hirf_evidence)
        self.assertEqual(both.requirements.filter(automatic=True).count(), 1)
        self.assertEqual(Connector.objects.get(connector_id="D2222A").hirf_evidence["review_reason"],
                         "prefix_ambiguity")
        self.assertEqual(Connector.objects.get(connector_id="DM3333A").hirf_evidence["review_reason"],
                         "classification_mismatch")
        preview = self.client.get(reverse("connector_hirf_preview"),
                                  {"connector_id": "D2222A", "coordinate_system": "airplane"})
        self.assertTrue(preview.json()["references"]["airplane"]["prefix_ambiguity"])
