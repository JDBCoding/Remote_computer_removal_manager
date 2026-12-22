from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class NewFeatureHelpTests(TestCase):
    def test_mechanic_help_explains_new_workflows(self):
        response = self.client.get(reverse("how_to_use"))
        for section in ("connectors", "hirf-lookup", "ivt", "requirements", "locations"):
            self.assertContains(response, f'id="{section}"', count=1)
            self.assertContains(response, f'href="#{section}"', count=1)
        for text in ("XML-imported locations", "when you leave the Connector ID field",
                     "Match in the opposite reference or both", "Copy flag notes exactly",
                     "BAC1234-12", "Locate in IVT", "M/W part number"):
            self.assertContains(response, text)
        self.assertNotContains(response, reverse("admin:core_connector_import_xml"))

    def test_admin_help_documents_refresh_and_configuration(self):
        self.client.force_login(get_user_model().objects.create_superuser(username="help-admin", password="test"))
        response = self.client.get(reverse("how_to_use"))
        for text in ("Refresh connector HIRF requirements", "RM_BAC_URL_TEMPLATE",
                     "Only active superusers can correct", reverse("admin:core_connector_import_xml"),
                     reverse("admin:core_hirfreference_upload")):
            self.assertContains(response, text)
