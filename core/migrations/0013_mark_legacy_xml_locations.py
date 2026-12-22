"""Preserve identifiable legacy XML provenance even if names or notes change."""
from django.db import migrations
from django.db.models import Q


def mark_legacy_xml_locations(apps, schema_editor):
    locations = apps.get_model("core", "PartInstallation").objects.using(schema_editor.connection.alias)
    locations.filter(xml_source_data={}).filter(
        Q(xml_source_id__isnull=True) | Q(xml_source_id="")
    ).filter(
        Q(name__startswith="XML reference ") | Q(notes__startswith="Unverified source XYZ midpoint: ")
    ).update(xml_source_data={"legacy_import": True})


class Migration(migrations.Migration):
    dependencies = [("core", "0012_hirf_reference_review")]
    operations = [migrations.RunPython(mark_legacy_xml_locations, migrations.RunPython.noop)]
