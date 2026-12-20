import django.db.models.deletion
import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0003_deletion_review")]
    operations = [
        migrations.CreateModel(
            name="RemovalPackage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100)),
                ("keywords", models.CharField(blank=True, max_length=240)),
                ("description", models.TextField(blank=True, max_length=2000)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["name", "pk"]},
        ),
        migrations.CreateModel(
            name="RemovalPackageMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("package", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="members", to="core.removalpackage")),
                ("part", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="package_memberships", to="core.part")),
            ],
        ),
        migrations.AddField(
            model_name="removalpackage", name="parts",
            field=models.ManyToManyField(related_name="removal_packages", through="core.RemovalPackageMember", to="core.part"),
        ),
        migrations.CreateModel(
            name="RemovalPackageRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.PositiveIntegerField()),
                ("name", models.CharField(max_length=100)),
                ("keywords", models.CharField(blank=True, max_length=240)),
                ("description", models.TextField(blank=True, max_length=2000)),
                ("part_numbers", models.JSONField(default=list)),
                ("changed_by", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("package", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="revisions", to="core.removalpackage")),
            ],
            options={"ordering": ["-number"]},
        ),
        migrations.AddConstraint(
            model_name="removalpackage",
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower("name"), name="unique_removal_package_name_ci"),
        ),
        migrations.AddConstraint(
            model_name="removalpackagemember",
            constraint=models.UniqueConstraint(fields=("package", "part"), name="unique_removal_package_member"),
        ),
        migrations.AddConstraint(
            model_name="removalpackagerevision",
            constraint=models.UniqueConstraint(fields=("package", "number"), name="unique_removal_package_revision"),
        ),
    ]
