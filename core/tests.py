from django.test import TestCase
from django.urls import reverse
from core.models import Part, InstallationRequirement


class PartWorkflowTests(TestCase):
    def setUp(self):
        self.part = Part.objects.create(part_number="TEST-001", description="Synthetic part")
        self.location = self.part.ensure_default_installation()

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

    def test_search_matches_part_and_drawing_only(self):
        other = Part.objects.create(part_number="OTHER-001", description="TEST-001")
        self.location.drawing_refs.create(dwg="DWG-123")
        self.location.drawing_refs.create(dwg="DWG-123", sht="2")
        for query in ("test-001", "dwg-123", "123"):
            response = self.client.get(reverse("home"), {"q": query})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(list(response.context["parts"]), [self.part])
        response = self.client.get(reverse("home"), {"q": "Synthetic"})
        self.assertEqual(list(response.context["parts"]), [])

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
        self.assertEqual(self.part.deletion_reason, "Synthetic review")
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
        from unittest.mock import patch
        with patch.dict("os.environ", {"RM_SMTP_HOST": "", "RM_SMTP_FROM": "", "RM_FEEDBACK_EMAIL": ""}), patch("core.feedback.get_connection") as connection:
            self.assertContains(self.client.get(reverse("home")), "Contact Me")
            response = self.client.get(reverse("contact"))
            self.assertContains(response, "Feedback email is not configured")
            response = self.client.post(reverse("contact"), self.payload)
            self.assertContains(response, "Feedback email is not configured", status_code=503)
            connection.assert_not_called()

    def test_invalid_feedback_rejected(self):
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection") as connection:
            for changes in ({"category": "invalid"}, {"subject": ""}, {"message": " "},
                            {"message": "X" * 2001}, {"reply_email": "not an email"}):
                response = self.client.post(reverse("contact"), dict(self.payload, **changes))
                self.assertEqual(response.status_code, 400)
            connection.assert_not_called()

    def test_feedback_uses_fixed_configured_recipient_and_plain_text(self):
        from unittest.mock import patch
        from django.core import mail
        from django.core.mail import get_connection
        backend = get_connection("django.core.mail.backends.locmem.EmailBackend")
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection", return_value=backend) as connection:
            response = self.client.post(reverse("contact"), dict(self.payload, recipient="another@example.invalid"), follow=True)
            self.assertContains(response, "Your feedback was sent")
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

    def test_failed_relay_does_not_claim_success_and_preserves_text(self):
        from unittest.mock import patch
        with patch.dict("os.environ", self.config), patch("core.feedback.get_connection", side_effect=OSError("Synthetic failure")):
            response = self.client.post(reverse("contact"), self.payload)
            self.assertContains(response, "Your message was not sent", status_code=503)
            self.assertContains(response, self.payload["message"], status_code=503)
            self.assertNotIn("feedback_sent_at", self.client.session)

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
