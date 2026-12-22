from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .models import Connector, Part
from .templatetags.bac_links import BAC_PATTERN, link_bac


TEST_TEMPLATE = "https://example.invalid/spec?number={spec}&mode=view"


class BACLinkTests(SimpleTestCase):
    def test_recognition_and_token_boundaries(self):
        note = "BAC1234, bac5678-12; BAC1234-123 BAC12345 ABAC1234 BAC1234A BAC1234-9."
        self.assertEqual(BAC_PATTERN.findall(note), ["BAC1234", "bac5678-12", "BAC1234-9"])

    @override_settings(RM_BAC_URL_TEMPLATE="https://example.invalid/search?action=view&n={spec}")
    def test_single_digit_suffix_and_base_spec(self):
        result = link_bac("BAC1234-4 and BAC1234 and BAC1234-12")
        for spec in ("BAC1234-4", "BAC1234", "BAC1234-12"):
            self.assertIn(f'href="https://example.invalid/search?action=view&amp;n={spec}"', result)
        self.assertEqual(result.count("<a "), 3)

    @override_settings(RM_BAC_URL_TEMPLATE="")
    def test_unconfigured_preserves_text_and_escapes_html(self):
        self.assertEqual(link_bac("BAC1234\n<script>"), "BAC1234<br>&lt;script&gt;")

    @override_settings(RM_BAC_URL_TEMPLATE=TEST_TEMPLATE)
    def test_multiple_links_original_case_and_safe_html(self):
        result = link_bac("Use BAC1234 and bac5678-12.\n<em>&")
        self.assertIn('href="https://example.invalid/spec?number=BAC1234&amp;mode=view"', result)
        self.assertIn('href="https://example.invalid/spec?number=BAC5678-12&amp;mode=view"', result)
        self.assertIn(">bac5678-12</a>", result)
        self.assertIn("<br>&lt;em&gt;&amp;", result)
        self.assertEqual(result.count("<a "), 2)

    def test_invalid_templates_do_not_create_links(self):
        for pattern in ("javascript:{spec}", "https://", "https://{spec}.example.invalid/", "https://example.invalid/no-placeholder"):
            with self.subTest(pattern=pattern), override_settings(RM_BAC_URL_TEMPLATE=pattern):
                self.assertEqual(link_bac("BAC1234"), "BAC1234")


class BACRequirementDisplayTests(TestCase):
    def setUp(self):
        self.note = "Use BAC1234 and BAC5678-12.\nKeep this note unchanged."
        self.part = Part.objects.create(part_number="TEST-BAC-PART", description="Synthetic")
        self.part_req = self.part.requirements.create(requirement_type="TORQUE", note=self.note)
        self.connector = Connector.objects.create(connector_id="TEST-BAC-C", coordinate_system="airplane",
                                                  sta="1", bl="2", wl="3")
        self.connector_req = self.connector.requirements.create(requirement_type="BOND", note=self.note)

    @override_settings(RM_BAC_URL_TEMPLATE=TEST_TEMPLATE)
    def test_saved_notes_link_in_both_catalogues_without_database_changes(self):
        for url, args in [(reverse("home"), {"part_number": self.part.pk}),
                          (reverse("connector_home"), {"connector": self.connector.pk})]:
            response = self.client.get(url, args)
            self.assertContains(response, 'href="https://example.invalid/spec?number=BAC1234&amp;mode=view"')
            self.assertContains(response, 'href="https://example.invalid/spec?number=BAC5678-12&amp;mode=view"')
        self.part_req.refresh_from_db()
        self.connector_req.refresh_from_db()
        self.assertEqual(self.part_req.note, self.note)
        self.assertEqual(self.connector_req.note, self.note)

    @override_settings(RM_BAC_URL_TEMPLATE="")
    def test_no_links_until_configured_and_helper_on_add_edit_pages(self):
        for url, args in [(reverse("home"), {"part_number": self.part.pk}),
                          (reverse("connector_home"), {"connector": self.connector.pk})]:
            response = self.client.get(url, args)
            self.assertContains(response, "Use BAC1234 and BAC5678-12.")
            self.assertNotContains(response, 'href="https://example.invalid/spec')
        for url in [reverse("add_part"), reverse("connector_add"),
                    reverse("connector_edit", args=[self.connector.pk]),
                    reverse("edit_part", args=[self.part.pk])]:
            self.assertContains(self.client.get(url), "Copy flag notes exactly as written on the applicable PL drawing.")
