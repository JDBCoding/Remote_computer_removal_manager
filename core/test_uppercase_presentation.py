from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse


class UppercasePresentationTests(TestCase):
    def test_shared_style_loaded_on_app_and_help(self):
        for name in ("home", "how_to_use", "connector_home", "workspace"):
            self.assertContains(self.client.get(reverse(name)), "core/uppercase.css")

    def test_admin_uses_shared_style(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username="case-admin", password="test"))
        self.assertContains(self.client.get(reverse("admin:index")), "core/uppercase.css")

    def test_stylesheet_preserves_case_sensitive_fields(self):
        with open(finders.find("core/uppercase.css"), encoding="utf-8") as stylesheet:
            css = stylesheet.read()
        self.assertIn("text-transform: uppercase !important", css)
        self.assertIn('input[type="password"]', css)
        self.assertIn("text-transform: none !important", css)
