from collections import Counter

from django.db import migrations


def revalidate_prefixes(apps, schema_editor):
    from core.hirf import index_pages, sync_hirf

    db = schema_editor.connection.alias
    Connector = apps.get_model("core", "Connector")
    HIRFReference = apps.get_model("core", "HIRFReference")
    references = {
        ref.coordinate_system: (ref, index_pages(ref.pages))
        for ref in HIRFReference.objects.using(db).defer("pdf_data")
    }
    # Do not alter existing records on the basis of an incomplete reference set.
    if not all(category in references and any(
            text.strip() for text in references[category][0].pages)
            for category in ("airplane", "boom")):
        print("HIRF prefix refresh skipped: both searchable references are required. "
              "Use Refresh connector HIRF requirements after loading both references.")
        return

    counts = Counter()
    for connector in Connector.objects.using(db).all().iterator():
        previous = (connector.hirf_status, connector.hirf_evidence)
        ref, index = references.get(connector.coordinate_system, (None, None))
        if ref is None:
            counts["invalid_category"] += 1
            continue
        status = sync_hirf(connector, reference=ref, index=index, references=references)
        counts["checked"] += 1
        counts[status] += 1
        counts["changed" if previous != (status, connector.hirf_evidence) else "unchanged"] += 1
    print("HIRF prefix refresh: " + ", ".join(
        f"{key}={counts[key]}" for key in ("checked", "changed", "unchanged", "found",
                                          "review", "not_confirmed", "incomplete", "invalid_category")))


class Migration(migrations.Migration):
    dependencies = [("core", "0017_manual_ivt_limits")]
    operations = [
        migrations.RunPython(revalidate_prefixes, migrations.RunPython.noop),
    ]
