from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0004_removal_packages")]
    operations = [
        migrations.CreateModel(
            name="SoftwareFeedback",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("category", models.CharField(choices=[("bug", "Something isn't working"), ("idea", "Improvement or feature idea"), ("other", "General feedback")], max_length=10)),
                ("subject", models.CharField(max_length=120)),
                ("message", models.TextField(max_length=2000)),
                ("reply_email", models.EmailField(blank=True, max_length=254)),
                ("status", models.CharField(choices=[("new", "New"), ("review", "Under review"), ("progress", "In progress"), ("resolved", "Resolved")], default="new", max_length=10)),
                ("admin_notes", models.TextField(blank=True, max_length=2000)),
                ("email_status", models.CharField(choices=[("not_configured", "Not configured"), ("pending", "Pending"), ("sent", "Sent"), ("failed", "Failed")], default="not_configured", max_length=16)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-created_at", "-pk"], "verbose_name": "software feedback", "verbose_name_plural": "Feedback inbox"},
        ),
    ]
