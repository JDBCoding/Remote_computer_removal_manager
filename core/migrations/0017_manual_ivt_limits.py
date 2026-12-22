from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("core", "0016_connector_requirement_other")]
    operations = [
        migrations.AddField(model_name="partinstallation", name="ivt_limits_data",
                            field=models.JSONField(default=dict, blank=True, editable=False)),
        migrations.AddField(model_name="connector", name="ivt_limits_data",
                            field=models.JSONField(default=dict, blank=True, editable=False)),
    ]
