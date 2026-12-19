from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0002_installation_references")]
    operations = [
        migrations.AddField(model_name="part", name="deletion_reason", field=models.TextField(blank=True)),
        migrations.AddField(model_name="part", name="deletion_flagged_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="part", name="deletion_notified_at", field=models.DateTimeField(null=True, blank=True)),
    ]
