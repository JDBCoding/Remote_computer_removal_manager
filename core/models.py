import uuid
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.db.models import Case, When, IntegerField, Value, F, CharField
from django.db.models.functions import Lower


INSTALLATION_REQUIREMENTS = [
    ("TORQUE", "TORQUE"),
    ("SEAL", "SEAL"),
    ("BOND", "BOND"),
    ("HIRF", "HIRF"),
    ("FINISH", "FINISH"),
    ("RETEST", "RETEST"),
    ("DCMA", "DCMA"),
    ("OTHER", "OTHER"),
    ("GEN_NOTE", "GENERAL NOTES")
    
]


class PartQuerySet(models.QuerySet):
   def sorted_for_planning(self):
       return (
           self.annotate(
               starts_with_number=Case(
                   When(part_number__regex=r'^[0-9]', then=Value(0)),  # numbers first
                   default=Value(1),  # letters second
                   output_field=IntegerField(),
               )
           )
           .annotate(
               number_sort=Case(
                   When(part_number__regex=r'^[0-9]', then=F("part_number")),
                   default=Value(""),
                   output_field=CharField(),
               )
           )
           .annotate(
               letter_sort=Case(
                   When(part_number__regex=r'^[A-Za-z]', then=F("part_number")),
                   default=Value(""),
                   output_field=CharField(),
               )
           )
           .order_by(
               "starts_with_number",   # numbers first
               "-number_sort",         # numbers HIGH -> LOW
               "letter_sort",          # letters A -> Z
           )
       )

class Part(models.Model):
   objects = PartQuerySet.as_manager()
   id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
   part_number = models.CharField(max_length=64, primary_key=True)
   description = models.TextField(max_length=255, blank=False)
   notes = models.TextField(blank=True)
   deletion_reason = models.TextField(blank=True)
   deletion_flagged_at = models.DateTimeField(null=True, blank=True)
   deletion_notified_at = models.DateTimeField(null=True, blank=True)
   def ensure_default_installation(self):
       existing = self.installations.order_by('pk').first()
       return existing if existing else self.installations.create(name='DEFAULT')

   @property
   def search_drawings(self):
       return ' '.join(ref.dwg for location in self.installations.all() for ref in location.drawing_refs.all())

   def __str__(self):
       return self.part_number
   def save(self, *args, **kwargs):
       uppercase_fields = [
           "part_number",
           "description",
       ]
       for field in uppercase_fields:
           value = getattr(self, field, None)
           if isinstance(value, str) and value:
               setattr(self, field, value.strip().upper())
       super().save(*args, **kwargs)

class PartInstallation(models.Model):
   part = models.ForeignKey(
       Part,
       on_delete=models.CASCADE,
       related_name='installations'
   )
   name = models.CharField(
       max_length=100,
       blank=True,
       default='DEFAULT'
   )
   xml_source_id = models.CharField(max_length=24, null=True, blank=True, editable=False)
   xml_source_data = models.JSONField(default=dict, blank=True, editable=False)
   sta = models.CharField(max_length=20, blank=True)
   bl = models.CharField(max_length=20, blank=True)
   wl = models.CharField(max_length=20, blank=True)
   notes = models.TextField(blank=True)
   created_at = models.DateTimeField(auto_now_add=True)
   class Meta:
       constraints = [models.UniqueConstraint(fields=["part", "xml_source_id"], name="unique_part_xml_source_id")]

   @property
   def xml_location_status(self):
       """Trust applies to source data, not a manually edited coordinate or buyoff."""
       if not self.xml_source_data.get("source_verified"):
           return ""
       from django.conf import settings
       from .parts_xml_import import coordinates_for_version, AIRPLANE_VERSION
       try:
           version = self.xml_source_data["conversion"]
           matches = (self.sta, self.bl, self.wl) == coordinates_for_version(self.xml_source_data["mid"], version)
       except (KeyError, TypeError, ValueError, OverflowError):
           matches = False
       if not matches:
           return "Verified XML source · location coordinates changed; review needed."
       if version == AIRPLANE_VERSION or settings.RM_BOOM_CONVERSION_VALIDATED:
           return "Verified XML location"
       return "Verified XML source · coordinate conversion provisional."

   def __str__(self):
       return f"{self.part.part_number} - {self.name}"

   
class DrawingReference(models.Model):
   installation = models.ForeignKey(
       PartInstallation,
       on_delete=models.CASCADE,
       related_name='drawing_refs'
   )
   dwg = models.CharField(max_length=50)
   sht = models.CharField(max_length=20, blank=True)
   rev = models.CharField(max_length=20, blank=True)
   note = models.CharField(max_length=255, blank=True)
   def __str__(self):
       return f"{self.dwg} | SHT {self.sht} | REV {self.rev}"

class InstallationRequirement(models.Model):
    part = models.ForeignKey(
        Part, on_delete=models.CASCADE, related_name="requirements"
    )
    requirement_type = models.CharField(
        max_length=10, choices=INSTALLATION_REQUIREMENTS
    )
    note = models.TextField(blank=True)  # <-- Add this

    def __str__(self):
        return f"{self.part.part_number} - {self.get_requirement_type_display()}"


class PlanningRequest(models.Model):
    job_number = models.CharField(
        max_length=10,
        blank=True,
        help_text="User-entered job number to help planning identify the job.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    parts = models.ManyToManyField(Part)


class PlanningRequestItem(models.Model):
    planning_request = models.ForeignKey(
        PlanningRequest, on_delete=models.CASCADE, related_name="items"
    )
    part = models.ForeignKey(Part, on_delete=models.CASCADE)
    operation = models.CharField(max_length=10)  # User provided

    def __str__(self):
        return f"WO {self.planning_request.job_number} - Op {self.operation} - Part {self.part.part_number}"


class RemovalPackage(models.Model):
    """A reusable grouping of historical reference records, not a removal sequence."""
    name = models.CharField(max_length=100)
    keywords = models.CharField(max_length=240, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    parts = models.ManyToManyField(Part, through="RemovalPackageMember",
                                   related_name="removal_packages")
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="unique_removal_package_name_ci"),
        ]

    def __str__(self):
        return self.name


class RemovalPackageMember(models.Model):
    package = models.ForeignKey(RemovalPackage, on_delete=models.CASCADE, related_name="members")
    # A linked part cannot disappear silently from an active reference package.
    part = models.ForeignKey(Part, on_delete=models.PROTECT, related_name="package_memberships")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["package", "part"], name="unique_removal_package_member"),
        ]


class RemovalPackageRevision(models.Model):
    package = models.ForeignKey(RemovalPackage, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    keywords = models.CharField(max_length=240, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    part_numbers = models.JSONField(default=list)
    changed_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["package", "number"], name="unique_removal_package_revision"),
        ]


class SoftwareFeedback(models.Model):
    """Software-only feedback retained in the local shop database."""
    CATEGORY_CHOICES = (
        ("bug", "Something isn't working"),
        ("idea", "Improvement or feature idea"),
        ("other", "General feedback"),
    )
    STATUS_CHOICES = (
        ("new", "New"),
        ("review", "Under review"),
        ("progress", "In progress"),
        ("resolved", "Resolved"),
    )
    EMAIL_CHOICES = (
        ("not_configured", "Not configured"),
        ("pending", "Pending"),
        ("sent", "Sent"),
        ("failed", "Failed"),
    )
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES)
    subject = models.CharField(max_length=120)
    message = models.TextField(max_length=2000)
    reply_email = models.EmailField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="new")
    admin_notes = models.TextField(blank=True, max_length=2000)
    email_status = models.CharField(max_length=16, choices=EMAIL_CHOICES, default="not_configured")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "software feedback"
        verbose_name_plural = "Feedback inbox"

    def __str__(self):
        return f"Feedback #{self.pk}: {self.subject}"
