from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0005_software_feedback")]

    operations = [
        migrations.AlterField(
            model_name="part",
            name="part_number",
            field=models.CharField(max_length=64, primary_key=True, serialize=False),
        ),
        migrations.AlterField(
            model_name="part",
            name="description",
            field=models.TextField(max_length=255),
        ),
    ]
