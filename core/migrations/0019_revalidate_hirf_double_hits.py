from django.db import migrations


def revalidate_double_hits(apps, schema_editor):
    from core.hirf import index_pages, sync_hirf

    db = schema_editor.connection.alias
    Connector = apps.get_model("core", "Connector")
    Reference = apps.get_model("core", "HIRFReference")
    references = {ref.coordinate_system: (ref, index_pages(ref.pages))
                  for ref in Reference.objects.using(db).defer("pdf_data")}
    if not all(category in references and any(
            text.strip() for text in references[category][0].pages)
            for category in ("airplane", "boom")):
        print("HIRF double-hit refresh skipped: load both searchable references and refresh.")
        return
    counts = {"found": 0, "review": 0, "other": 0}
    connectors = Connector.objects.using(db).filter(
        hirf_status="review", hirf_evidence__review_reason="both_documents")
    for connector in connectors.iterator():
        if connector.coordinate_system not in references:
            counts["other"] += 1
            continue
        ref, index = references[connector.coordinate_system]
        status = sync_hirf(connector, reference=ref, index=index, references=references)
        counts[status if status in ("found", "review") else "other"] += 1
    print("HIRF double-hit refresh: " + ", ".join(f"{key}={value}" for key, value in counts.items()))


class Migration(migrations.Migration):
    dependencies = [("core", "0018_revalidate_hirf_prefixes")]
    operations = [migrations.RunPython(revalidate_double_hits, migrations.RunPython.noop)]
