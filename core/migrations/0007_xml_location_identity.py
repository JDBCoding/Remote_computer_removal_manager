from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0006_expand_part_identifiers")]

    operations = [
        migrations.AddField(
            model_name="partinstallation",
            name="xml_source_id",
            field=models.CharField(max_length=24, null=True, blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="partinstallation",
            name="xml_source_data",
            field=models.JSONField(default=dict, blank=True, editable=False),
        ),
        migrations.AddConstraint(
            model_name="partinstallation",
            constraint=models.UniqueConstraint(fields=["part", "xml_source_id"], name="unique_part_xml_source_id"),
        ),
    ]
