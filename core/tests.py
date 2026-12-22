from django.test import TestCase
from django.urls import reverse
from core.models import Part, InstallationRequirement


class PartWorkflowTests(TestCase):
    def setUp(self):
        self.part = Part.objects.create(part_number="TEST-001", description="Synthetic part")
        self.location = self.part.ensure_default_installation()

    def test_home_navigation_groups_and_support_links(self):
        from django.contrib.auth import get_user_model
        from html.parser import HTMLParser

        class NavLinks(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_nav = False
                self.hrefs = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "nav":
                    self.in_nav = True
                if self.in_nav and tag == "a":
                    self.hrefs.append(attrs.get("href"))

            def handle_endtag(self, tag):
                if tag == "nav":
                    self.in_nav = False

        for admin in (False, True):
            if admin:
                user = get_user_model().objects.create_superuser(
                    username="nav-admin", password="test-password")
                self.client.force_login(user)
            else:
                self.client.logout()
            response = self.client.get(reverse("home"))
            parser = NavLinks()
            parser.feed(response.content.decode())
            expected = [reverse("home"), reverse("home"), reverse("package_list"),
                        reverse("workspace")]
            if admin:
                expected.append(reverse("software_updates"))
            expected += [reverse("admin:index"), reverse("how_to_use"), reverse("contact")]
            self.assertEqual(parser.hrefs, expected)
            self.assertContains(response, 'aria-current="page"', count=1)

    def test_default_location_is_idempotent(self):
        self.assertEqual(self.location.pk, self.part.ensure_default_installation().pk)
        self.assertEqual(self.part.installations.count(), 1)

    def test_get_does_not_create_location(self):
        response = self.client.get(reverse("add_install_location", args=[self.part.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.part.installations.count(), 1)

    def test_get_does_not_delete_requirement(self):
        req = InstallationRequirement.objects.create(part=self.part, requirement_type="TORQUE")
        url = reverse("edit_requirements", args=[self.part.pk])
        self.client.get(url, {"delete": req.pk})
        self.assertTrue(InstallationRequirement.objects.filter(pk=req.pk).exists())

    def test_planning_rejects_empty_selection(self):
        response = self.client.post(reverse("planning_request_create"), {})
        self.assertEqual(response.status_code, 400)

    def test_edit_form_disables_primary_key(self):
        from core.forms import PartForm
        form = PartForm(instance=self.part)
        self.assertTrue(form.fields["part_number"].disabled)

    def test_search_matches_part_drawing_and_description(self):
        other = Part.objects.create(part_number="OTHER-001", description="TEST-001")
        self.location.drawing_refs.create(dwg="DWG-123")
        self.location.drawing_refs.create(dwg="DWG-123", sht="2")
        for query in ("dwg-123", "123", "synthetic", "part synthetic"):
            with self.subTest(query=query):
                response = self.client.get(reverse("home"), {"q": query})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context["parts"]), [self.part])
        response = self.client.get(reverse("home"), {"q": "test-001"})
        self.assertCountEqual(response.context["parts"], [self.part, other])
        response = self.client.get(reverse("home"), {"q": "synthetic missing"})
        self.assertEqual(list(response.context["parts"]), [])
        self.assertContains(response, "No matching parts found.")

    def test_add_location_preserves_existing_location(self):
        self.location.sta = "100"
        self.location.save()
        response = self.client.post(reverse("add_install_location", args=[self.part.pk]), {
            "name": "", "sta": "200", "bl": "25", "wl": "50", "notes": "Synthetic",
            "drawings-TOTAL_FORMS": "1", "drawings-INITIAL_FORMS": "0",
            "drawings-0-dwg": "TEST-DWG", "drawings-0-sht": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.location.refresh_from_db()
        self.assertEqual(self.location.sta, "100")
        self.assertEqual(self.part.installations.count(), 2)
        self.assertEqual(self.part.installations.get(sta="200").drawing_refs.get().dwg, "TEST-DWG")

    def test_duplicate_part_redirects_to_existing_record(self):
        response = self.client.post(reverse("add_part"), {"part_number": "test-001"})
        self.assertRedirects(response, reverse("home") + "?part_number=TEST-001")
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(self.part.installations.count(), 1)

    def test_planning_uses_part_requirements_not_locations(self):
        self.location.sta = "SYNTHETIC-STA"
        self.location.save()
        self.location.drawing_refs.create(dwg="SYNTHETIC-DWG")
        self.part.installations.create(name="SECOND")
        InstallationRequirement.objects.create(part=self.part, requirement_type="TORQUE", note="Synthetic note")
        response = self.client.post(reverse("planning_request_create"), {
            "parts": [self.part.pk], "operations": ["010"], "job_number": "TEST",
        })
        self.assertEqual(response.status_code, 200)
        message = response.context["planning_message"]
        self.assertIn("OP: 010", message)
        self.assertEqual(message.count("TORQUE"), 1)
        self.assertNotIn("SYNTHETIC-STA", message)
        self.assertNotIn("SYNTHETIC-DWG", message)

    def test_general_note_requirement_can_be_added_and_displayed(self):
        url = reverse("edit_requirements", args=[self.part.pk])
        self.assertContains(self.client.get(url), "GENERAL NOTES")
        response = self.client.post(url, {
            "requirement_type": "GEN_NOTE", "note": "Synthetic general note",
        })
        self.assertEqual(response.status_code, 302)
        req = self.part.requirements.get(requirement_type="GEN_NOTE")
        self.assertEqual(req.get_requirement_type_display(), "GENERAL NOTES")
        self.assertEqual(req.note, "SYNTHETIC GENERAL NOTE")
        self.assertContains(self.client.get(url), "GENERAL NOTES")
        self.assertContains(self.client.get(reverse("home"), {"part_number": self.part.pk}), "GENERAL NOTES")
        response = self.client.post(reverse("planning_request_create"), {
            "parts": [self.part.pk], "operations": ["010"], "job_number": "TEST",
        })
        self.assertIn("GENERAL NOTES - SYNTHETIC GENERAL NOTE", response.context["planning_message"])
        self.assertNotIn("GEN_NOTE", response.context["planning_message"])

    def test_planning_same_part_multiple_operations(self):
        InstallationRequirement.objects.create(part=self.part, requirement_type="SEAL")
        response = self.client.post(reverse("planning_request_create"), {
            "parts": [self.part.pk, self.part.pk], "operations": ["010", "020"],
        })
        self.assertEqual(response.status_code, 200)
        message = response.context["planning_message"]
        self.assertIn("OP: 010", message)
        self.assertIn("OP: 020", message)
        self.assertEqual(message.count("SEAL"), 2)

    def test_planning_rejects_duplicate_part_operation_pair(self):
        response = self.client.post(reverse("planning_request_create"), {
            "parts": [self.part.pk, self.part.pk], "operations": ["010", "010"],
        })
        self.assertEqual(response.status_code, 400)

    def test_flag_is_idempotent_and_keeps_part(self):
        url = reverse("flag_part", args=[self.part.pk])
        self.client.post(url, {"reason": "Synthetic review"})
        self.part.refresh_from_db()
        stamp = self.part.deletion_flagged_at
        self.assertIsNotNone(stamp)
        self.client.post(url, {"reason": "Duplicate"})
        self.part.refresh_from_db()
        self.assertEqual(self.part.deletion_flagged_at, stamp)
        self.assertEqual(self.part.deletion_reason, "SYNTHETIC REVIEW")
        self.assertIsNone(self.part.deletion_notified_at)

    def test_numeric_part_requirements_route(self):
        part = Part.objects.create(part_number="12345", description="Synthetic numeric")
        response = self.client.get(reverse("edit_requirements", args=[part.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["part"], part)

    def test_anonymous_cannot_delete_part_in_admin(self):
        response = self.client.post(reverse("admin:core_part_delete", args=[self.part.pk]), {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Part.objects.filter(pk=self.part.pk).exists())

    def test_update_page_requires_superuser(self):
        self.assertEqual(self.client.get(reverse("software_updates")).status_code, 403)

    def test_flag_requires_reason(self):
        response = self.client.post(reverse("flag_part", args=[self.part.pk]), {"reason": " "})
        self.assertEqual(response.status_code, 400)
        self.part.refresh_from_db()
        self.assertIsNone(self.part.deletion_flagged_at)


class BackupTests(TestCase):
    def test_backup_preserves_committed_wal_data(self):
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from contextlib import closing
        from run_removal_manager import backup
        with TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite3"
            with closing(sqlite3.connect(path)) as source:
                source.execute("PRAGMA journal_mode=WAL")
                source.execute("CREATE TABLE sample (value TEXT)")
                source.execute("INSERT INTO sample VALUES ('synthetic')")
                source.commit()
                target = backup(path)
                with closing(sqlite3.connect(target)) as restored:
                    self.assertEqual(restored.execute("SELECT value FROM sample").fetchone(), ("synthetic",))
                    self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertFalse(list(target.parent.glob("*.partial")))

    def test_retention_keeps_recent_and_daily_snapshots(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from datetime import datetime, timedelta, timezone
        from run_removal_manager import prune_backups
        with TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite3"
            directory = path.parent / "backups"
            directory.mkdir()
            now = datetime.now(timezone.utc)
            day = (now - timedelta(days=3)).replace(hour=12)
            def snapshot(stamp):
                item = directory / stamp.strftime("shop-%Y%m%dT%H%M%S%fZ.sqlite3")
                item.touch()
                return item
            recent = snapshot(now - timedelta(hours=1))
            newest = snapshot(day)
            older = snapshot(day - timedelta(hours=1))
            expired = snapshot(now - timedelta(days=31))
            prune_backups(path)
            self.assertTrue(recent.exists())
            self.assertTrue(newest.exists())
            self.assertFalse(older.exists())
            self.assertFalse(expired.exists())


class UpdateCheckTests(TestCase):
    def test_version_validation(self):
        from core.updates import version_tuple
        self.assertEqual(version_tuple("v1.2.3"), (1, 2, 3))
        for invalid in (None, 123, "1.2", "v1.2.3-beta"):
            self.assertIsNone(version_tuple(invalid))

    def test_disabled_check_never_contacts_network(self):
        from unittest.mock import patch
        from core.updates import check_release
        with patch.dict("os.environ", {"RM_UPDATE_CHECK": "0"}), patch("core.updates.urlopen") as network:
            self.assertEqual(check_release(), {"state": "disabled"})
            network.assert_not_called()


class NotificationTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        self.part = Part.objects.create(part_number="MAIL-001", description="Synthetic", deletion_reason="Private synthetic reason", deletion_flagged_at=timezone.now())

    def test_notification_marks_success_and_does_not_resend(self):
        from unittest.mock import patch
        from django.core import mail
        from django.core.mail import get_connection
        from core.notifications import deliver_pending
        backend = get_connection("django.core.mail.backends.locmem.EmailBackend")
        with patch.dict("os.environ", {"RM_SMTP_HOST": "invalid.example", "RM_SMTP_FROM": "sender@example.invalid", "RM_REVIEW_EMAIL": "review@example.invalid"}), patch("core.notifications.get_connection", return_value=backend):
            deliver_pending()
            deliver_pending()
        self.part.refresh_from_db()
        self.assertIsNotNone(self.part.deletion_notified_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(self.part.pk, mail.outbox[0].body)
        self.assertNotIn(self.part.deletion_reason, mail.outbox[0].body)

    def test_failed_delivery_remains_pending(self):
        from unittest.mock import patch
        from core.notifications import deliver_pending
        with patch.dict("os.environ", {"RM_SMTP_HOST": "invalid.example", "RM_SMTP_FROM": "sender@example.invalid", "RM_REVIEW_EMAIL": "review@example.invalid"}), patch("core.notifications.get_connection", side_effect=OSError("Synthetic failure")):
            with self.assertRaises(OSError):
                deliver_pending()
        self.part.refresh_from_db()
        self.assertIsNone(self.part.deletion_notified_at)

    def test_unconfigured_delivery_never_connects(self):
        from unittest.mock import patch
        from core.notifications import deliver_pending
        with patch.dict("os.environ", {"RM_SMTP_HOST": "", "RM_SMTP_FROM": "", "RM_REVIEW_EMAIL": ""}), patch("core.notifications.get_connection") as connection:
            deliver_pending()
            connection.assert_not_called()


class FeedbackTests(TestCase):
    config = {
        "RM_SMTP_HOST": "synthetic.example.invalid",
        "RM_SMTP_PORT": "587",
        "RM_SMTP_FROM": "sender@example.invalid",
        "RM_FEEDBACK_EMAIL": "feedback@example.invalid",
        "RM_SMTP_USER": "",
        "RM_SMTP_PASSWORD": "",
    }
    payload = {
        "category": "idea", "subject": "Synthetic feature",
        "message": "Make the synthetic interface easier to use.",
        "reply_email": "tester@example.invalid",
    }

    def test_link_and_unconfigured_form_do_not_contact_network(self):
        from core.models import SoftwareFeedback
        from unittest.mock import patch
        with patch.dict("os.environ", {"RM_SMTP_HOST": "", "RM_SMTP_FROM": "", "RM_FEEDBACK_EMAIL": ""}), patch("core.feedback.get_connection") as connection:
            self.assertContains(self.client.get(reverse("home")), "Contact Me")
            response = self.client.get(reverse("contact"))
            self.assertContains(response, "Your feedback will still be saved")
            self.assertNotContains(response, 'disabled>Send Feedback')
            response = self.client.post(reverse("contact"), self.payload, follow=True)
            self.assertContains(response, "Your feedback was saved")
            feedback = SoftwareFeedback.objects.get()
            self.assertEqual(feedback.email_status, "not_configured")
            self.assertEqual(feedback.status, "new")
            self.assertEqual(feedback.message, self.payload["message"])
            connection.assert_not_called()

    def test_invalid_feedback_rejected(self):
        from core.models import SoftwareFeedback
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection") as connection:
            for changes in ({"category": "invalid"}, {"subject": ""}, {"message": " "},
                            {"message": "X" * 2001}, {"reply_email": "not an email"}):
                response = self.client.post(reverse("contact"), dict(self.payload, **changes))
                self.assertEqual(response.status_code, 400)
            self.assertFalse(SoftwareFeedback.objects.exists())
            connection.assert_not_called()

    def test_feedback_uses_fixed_configured_recipient_and_plain_text(self):
        from core.models import SoftwareFeedback
        from unittest.mock import patch
        from django.core import mail
        from django.core.mail import get_connection
        backend = get_connection("django.core.mail.backends.locmem.EmailBackend")
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection", return_value=backend) as connection:
            response = self.client.post(reverse("contact"), dict(self.payload, recipient="another@example.invalid"), follow=True)
            self.assertContains(response, "Your feedback was saved and emailed")
            feedback = SoftwareFeedback.objects.get()
            self.assertEqual(feedback.email_status, "sent")
            self.assertEqual(feedback.subject, self.payload["subject"])
            self.assertEqual(len(mail.outbox), 1)
            message = mail.outbox[0]
            self.assertEqual(message.to, ["feedback@example.invalid"])
            self.assertEqual(message.from_email, "sender@example.invalid")
            self.assertEqual(message.reply_to, ["tester@example.invalid"])
            self.assertEqual(message.subject, "Removal Manager: software feedback")
            self.assertIn("Improvement or feature idea", message.body)
            self.assertIn(self.payload["message"], message.body)
            self.assertEqual(message.content_subtype, "plain")
            connection.assert_called_once()
            self.assertTrue(connection.call_args.kwargs["use_tls"])
            # Prevent an immediate duplicate submission by the same browser.
            response = self.client.post(reverse("contact"), self.payload)
            self.assertEqual(response.status_code, 429)
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(SoftwareFeedback.objects.count(), 1)

    def test_failed_relay_keeps_feedback_and_reports_delivery_failure(self):
        from core.models import SoftwareFeedback
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection", side_effect=OSError("Synthetic failure")):
            response = self.client.post(reverse("contact"), self.payload, follow=True)
            self.assertContains(response, "but the email could not be sent")
            feedback = SoftwareFeedback.objects.get()
            self.assertEqual(feedback.email_status, "failed")
            self.assertEqual(feedback.message, self.payload["message"])
            self.assertEqual(self.client.post(reverse("contact"), self.payload).status_code, 429)
            self.assertEqual(SoftwareFeedback.objects.count(), 1)

    def test_database_error_preserves_form_without_sending_email(self):
        from django.db import OperationalError
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection") as connection, patch("core.feedback.SoftwareFeedback.objects.create", side_effect=OperationalError("Synthetic failure")):
            response = self.client.post(reverse("contact"), self.payload)
            self.assertContains(response, "Your feedback could not be saved", status_code=503)
            self.assertContains(response, self.payload["message"], status_code=503)
            connection.assert_not_called()
            self.assertNotIn("feedback_sent_at", self.client.session)

    def test_feedback_inbox_is_superuser_only_and_tracks_status(self):
        from django.contrib.auth import get_user_model
        from core.models import SoftwareFeedback
        feedback = SoftwareFeedback.objects.create(**self.payload)
        inbox = reverse("admin:core_softwarefeedback_changelist")
        change = reverse("admin:core_softwarefeedback_change", args=[feedback.pk])
        self.assertEqual(self.client.get(inbox).status_code, 302)
        staff = get_user_model().objects.create_user(username="synthetic-staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(inbox).status_code, 302)
        admin = get_user_model().objects.create_superuser(username="synthetic-feedback-admin", password="synthetic-only")
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("contact")), "Feedback Inbox")
        self.assertContains(self.client.get(inbox), feedback.subject)
        self.assertContains(self.client.get(change), feedback.message)
        response = self.client.post(change, {"status": "resolved", "admin_notes": "Synthetic resolution", "subject": "Altered", "email_status": "sent"})
        self.assertEqual(response.status_code, 302)
        feedback.refresh_from_db()
        self.assertEqual(feedback.status, "resolved")
        self.assertEqual(feedback.admin_notes, "Synthetic resolution")
        self.assertEqual(feedback.subject, self.payload["subject"])
        self.assertEqual(feedback.email_status, "not_configured")

    def test_feedback_requires_csrf(self):
        from django.test import Client
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection") as connection:
            response = Client(enforce_csrf_checks=True).post(reverse("contact"), self.payload)
            self.assertEqual(response.status_code, 403)
            connection.assert_not_called()

    def test_invalid_smtp_configuration_is_disabled(self):
        from unittest.mock import patch
        from core.feedback import feedback_configuration
        for changes in ({"RM_FEEDBACK_EMAIL": "not an address"}, {"RM_SMTP_PORT": "0"}, {"RM_SMTP_PORT": "bad"}):
            with patch.dict("os.environ", dict(self.config, **changes)):
                self.assertIsNone(feedback_configuration())


    def test_outlook_transport_uses_fixed_recipient_and_json_stdin(self):
        import json
        from unittest.mock import patch
        from core.models import SoftwareFeedback
        from subprocess import CompletedProcess
        with patch.dict("os.environ", dict(self.config, RM_FEEDBACK_TRANSPORT="outlook")), patch("core.feedback.sys.platform", "win32"), patch("core.feedback.subprocess.run", return_value=CompletedProcess([], 0)) as run:
            response = self.client.post(reverse("contact"), dict(self.payload, message="Synthetic café; $() ` test", recipient="other@example.invalid"), follow=True)
            self.assertContains(response, "Your feedback was saved and emailed")
            self.assertEqual(SoftwareFeedback.objects.get().email_status, "sent")
            args, kwargs = run.call_args
            data = json.loads(kwargs["input"])
            self.assertEqual(data["recipient"], self.config["RM_FEEDBACK_EMAIL"])
            self.assertIn("Synthetic café; $() ` test", data["body"])
            self.assertNotIn(data["body"], args[0])
            self.assertEqual(kwargs["timeout"], 30)

    def test_outlook_timeout_preserves_feedback_as_pending(self):
        from unittest.mock import patch
        from subprocess import TimeoutExpired
        from core.models import SoftwareFeedback
        with patch.dict("os.environ", dict(self.config, RM_FEEDBACK_TRANSPORT="outlook")), patch("core.feedback.sys.platform", "win32"), patch("core.feedback.subprocess.run", side_effect=TimeoutExpired("synthetic", 30)):
            response = self.client.post(reverse("contact"), self.payload, follow=True)
            self.assertContains(response, "email submission could not be confirmed")
            self.assertEqual(SoftwareFeedback.objects.get().email_status, "pending")

    def test_admin_retry_only_unsent_feedback(self):
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from core.models import SoftwareFeedback
        feedback = SoftwareFeedback.objects.create(**self.payload)
        user = get_user_model().objects.create_superuser(username="retry-admin", password="synthetic-only")
        self.client.force_login(user)
        inbox = reverse("admin:core_softwarefeedback_changelist")
        data = {"action": "retry_feedback_email", "_selected_action": [feedback.pk], "index": 0}
        with patch.dict("os.environ", self.config), patch("core.admin.send_feedback_email") as send:
            self.assertEqual(self.client.post(inbox, data).status_code, 302)
            feedback.refresh_from_db()
            self.assertEqual(feedback.email_status, "sent")
            self.client.post(inbox, data)
            send.assert_called_once()


class RemovalPackageTests(TestCase):
    def setUp(self):
        from core.models import RemovalPackage
        self.model = RemovalPackage
        self.a = Part.objects.create(part_number="PACKAGE-A", description="Synthetic alpha")
        self.b = Part.objects.create(part_number="PACKAGE-B", description="Synthetic beta")
        self.c = Part.objects.create(part_number="PACKAGE-C", description="Synthetic gamma")
        self.a.ensure_default_installation()

    def create_package(self, name="Synthetic package", parts=None, **extra):
        data = {"name": name, "keywords": "fixture repeated", "description": "Synthetic reference collection",
                "parts": parts if parts is not None else [self.a.pk, self.b.pk]}
        data.update(extra)
        response = self.client.post(reverse("package_create"), data)
        self.assertEqual(response.status_code, 302, response.context and response.context.get("form").errors)
        return self.model.objects.get(name=name)

    def test_reusable_membership_and_related_package_links(self):
        first = self.create_package()
        second = self.create_package(name="Synthetic second", parts=[self.b.pk, self.c.pk])
        self.assertEqual(set(first.parts.values_list("pk", flat=True)), {self.a.pk, self.b.pk})
        self.assertEqual(set(second.parts.values_list("pk", flat=True)), {self.b.pk, self.c.pk})
        self.assertEqual(Part.objects.count(), 3)
        self.assertEqual(self.b.removal_packages.count(), 2)
        self.assertEqual(first.revisions.get().part_numbers, [self.a.pk, self.b.pk])
        response = self.client.get(reverse("home"), {"part_number": self.b.pk})
        self.assertContains(response, first.name)
        self.assertContains(response, second.name)
        self.b.description = "Synthetic updated"
        self.b.save()
        self.assertContains(self.client.get(reverse("package_detail", args=[first.pk])), "SYNTHETIC UPDATED")
        self.assertContains(self.client.get(reverse("package_detail", args=[second.pk])), "SYNTHETIC UPDATED")

    def test_search_name_keywords_and_existing_member(self):
        first = self.create_package()
        second = self.create_package(name="Different group", parts=[self.c.pk], keywords="alternative")
        for query in ("synthetic package", "fixture", "package-a", "synthetic alpha"):
            response = self.client.get(reverse("package_list"), {"q": query})
            self.assertEqual(list(response.context["packages"]), [first])
            self.assertEqual(response.context["packages"][0].part_count, 2)
        self.assertEqual(list(self.client.get(reverse("package_list"), {"q": "alternative"}).context["packages"]), [second])

    def test_package_pagination_has_stable_order(self):
        import warnings
        from django.core.paginator import UnorderedObjectListWarning
        names = [f"Synthetic group {i:02}" for i in range(25)]
        for name in reversed(names):
            self.create_package(name=name, parts=[self.a.pk])
        with warnings.catch_warnings():
            warnings.simplefilter("error", UnorderedObjectListWarning)
            page1 = self.client.get(reverse("package_list"), {"q": "fixture"}).context["packages"]
            page2 = self.client.get(reverse("package_list"), {"q": "fixture", "page": 2}).context["packages"]
        self.assertEqual([item.name for item in page1], [name.upper() for name in names[:24]])
        self.assertEqual([item.name for item in page2], [name.upper() for name in names[24:]])

    def test_no_empty_unknown_or_duplicate_name_package(self):
        first = self.create_package()
        for data in ({"name": "Empty", "parts": []}, {"name": "Unknown", "parts": ["DOES-NOT-EXIST"]},
                     {"name": "  synthetic PACKAGE  ", "parts": [self.a.pk]}, {"name": " ", "parts": [self.a.pk]}):
            response = self.client.post(reverse("package_create"), data)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.model.objects.count(), 1)
        self.assertEqual(first.revisions.count(), 1)

    def test_package_preselects_part_from_home(self):
        response = self.client.get(reverse("package_create"), {"part": self.a.pk})
        self.assertEqual(response.context["selected_parts"], {self.a.pk})
        self.assertEqual(self.client.get(reverse("package_create"), {"part": "MISSING"}).status_code, 404)

    def test_edit_revision_and_stale_submission(self):
        package = self.create_package()
        url = reverse("package_edit", args=[package.pk])
        payload = {"name": package.name, "keywords": "changed", "description": "Synthetic revision",
                   "parts": [self.b.pk, self.c.pk], "revision": 1}
        self.assertRedirects(self.client.post(url, payload), reverse("package_detail", args=[package.pk]))
        package.refresh_from_db()
        self.assertEqual(package.revision, 2)
        self.assertEqual(set(package.parts.values_list("pk", flat=True)), {self.b.pk, self.c.pk})
        history = list(package.revisions.all())
        self.assertEqual([r.number for r in history], [2, 1])
        self.assertEqual(history[1].part_numbers, [self.a.pk, self.b.pk])
        self.assertEqual(history[0].part_numbers, [self.b.pk, self.c.pk])
        self.assertContains(self.client.get(reverse("package_history", args=[package.pk])), "Revision 1")
        response = self.client.post(url, dict(payload, keywords="stale change"))
        self.assertContains(response, "CHANGED while you were editing", status_code=409)
        package.refresh_from_db()
        self.assertEqual(package.keywords, "CHANGED")
        self.assertEqual(package.revisions.count(), 2)
        # An unchanged save is not a new revision.
        self.assertEqual(self.client.post(url, dict(payload, revision=2)).status_code, 302)
        package.refresh_from_db()
        self.assertEqual(package.revision, 2)

    def test_no_edits_on_get_and_csrf_required(self):
        from django.test import Client
        package = self.create_package()
        self.assertEqual(self.client.get(reverse("package_edit", args=[package.pk])).status_code, 200)
        self.assertEqual(package.revisions.count(), 1)
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse("package_create"),
                          {"name": "Unauthorized", "parts": [self.a.pk]}).status_code, 403)

    def test_protected_membership_and_flagged_part_visibility(self):
        from django.db.models.deletion import ProtectedError
        from django.utils import timezone
        package = self.create_package()
        with self.assertRaises(ProtectedError):
            self.a.delete()
        self.a.deletion_flagged_at = timezone.now()
        self.a.save(update_fields=["deletion_flagged_at"])
        self.assertContains(self.client.get(reverse("package_detail", args=[package.pk])), "Pending deletion review")
        self.assertEqual(package.parts.count(), 2)

    def test_planning_prefill_is_editable_and_operations_are_required(self):
        package = self.create_package()
        response = self.client.get(reverse("package_plan", args=[package.pk]))
        self.assertEqual(response.context["package_part_numbers"], [self.a.pk, self.b.pk])
        self.assertContains(response, package.name)
        self.assertContains(response, "package-part-numbers")
        self.assertEqual(self.client.post(reverse("planning_request_create"),
                         {"parts": [self.a.pk, self.b.pk], "operations": ["010", ""]}).status_code, 400)
        response = self.client.post(reverse("planning_request_create"), {"parts": [self.a.pk], "operations": ["010"]})
        self.assertContains(response, "OP: 010")
        self.assertContains(response, self.a.pk)
        self.assertNotContains(response, self.b.pk)
        self.assertEqual(package.parts.count(), 2)

    def test_package_size_limit(self):
        from core.packages import MAX_PACKAGE_PARTS
        parts = [Part(part_number=f"SYN-{i:03}", description="Synthetic") for i in range(MAX_PACKAGE_PARTS + 1)]
        Part.objects.bulk_create(parts)
        response = self.client.post(reverse("package_create"),
                     {"name": "Too large", "parts": [part.pk for part in parts]})
        self.assertContains(response, "Select no more than", status_code=400)
        self.assertFalse(self.model.objects.filter(name="Too large").exists())


from django.test import TransactionTestCase


class PackageMigrationTests(TransactionTestCase):
    """Run the upgrade from the preceding schema on Django's isolated test database."""
    def test_package_migration_preserves_existing_reference_records(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        previous = [("core", "0003_deletion_review")]
        current = [("core", "0004_removal_packages")]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(previous)
            old = executor.loader.project_state(previous).apps
            old_part = old.get_model("core", "Part").objects.create(part_number="MIGRATION-001", description="SYNTHETIC")
            old.get_model("core", "PartInstallation").objects.create(part_id=old_part.pk, name="SYNTHETIC")
            MigrationExecutor(connection).migrate(current)
            historical = MigrationExecutor(connection).loader.project_state(current).apps
            part = historical.get_model("core", "Part").objects.get(pk="MIGRATION-001")
            self.assertEqual(part.description, "SYNTHETIC")
            self.assertEqual(part.installations.get().name, "SYNTHETIC")
            self.assertEqual(historical.get_model("core", "RemovalPackage").objects.count(), 0)
            # Upgrade the same existing records through all subsequent migrations.
            latest = MigrationExecutor(connection)
            latest.migrate(latest.loader.graph.leaf_nodes())
            part = Part.objects.get(pk="MIGRATION-001")
            self.assertEqual(part.installations.get().name, "SYNTHETIC")
            self.assertIsNone(part.installations.get().xml_source_id)
            self.assertEqual(part.installations.get().xml_source_data, {})
        finally:
            latest = MigrationExecutor(connection)
            latest.migrate(latest.loader.graph.leaf_nodes())


class HelpGuideTests(TestCase):
    def test_help_documents_user_and_admin_workflows(self):
        response = self.client.get(reverse("how_to_use"))
        self.assertEqual(response.status_code, 200)
        for section in ("parts", "locations", "requirements", "packages",
                        "workspace", "planning", "feedback", "admin",
                        "import", "review", "maintenance", "handoff"):
            self.assertContains(response, f'id="{section}"', count=1)
            self.assertContains(response, f'href="#{section}"', count=1)
        self.assertContains(response, "Administrator handoff checklist")
        self.assertContains(response, "does not communicate directly with MESCI")
        self.assertNotContains(response, "Open XML Import")

    def test_administrator_help_has_direct_management_links(self):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_superuser(
            username="guide-admin", password="test-password")
        self.client.force_login(user)
        response = self.client.get(reverse("how_to_use"))
        self.assertContains(response, "Open XML Import")
        self.assertContains(response, reverse("admin:core_part_import_xml"))
        self.assertContains(response, reverse("admin:core_softwarefeedback_changelist"))
