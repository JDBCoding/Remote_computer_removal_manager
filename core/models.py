import uuid
import re
from django.db import models
from django.core.exceptions import ValidationError
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.db.models import Case, When, IntegerField, Value, F, CharField
from django.db.models.functions import Lower


COORDINATE_SYSTEMS = [("airplane", "Airplane"), ("boom", "Boom")]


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



# Normalize human-entered manufacturing text, not source evidence or internal keys.
# Preserve literal URLs and email addresses embedded in notes.
_CASE_SENSITIVE = re.compile(r"(?:https?://|ftp://|www\.)[^\s<>]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", re.IGNORECASE)


def uppercase_manufacturing_text(value):
    if not isinstance(value, str):
        return value
    pieces = []
    end = 0
    for match in _CASE_SENSITIVE.finditer(value):
        pieces.extend((value[end:match.start()].upper(), match.group()))
        end = match.end()
    pieces.append(value[end:].upper())
    return "".join(pieces)


class UppercaseManufacturingMixin:
    uppercase_fields = ()

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        for field in self.uppercase_fields:
            if fields is None or field in fields:
                setattr(self, field, uppercase_manufacturing_text(getattr(self, field)))
        super().save(*args, **kwargs)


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

class Part(UppercaseManufacturingMixin, models.Model):
   uppercase_fields = ("notes", "deletion_reason")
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

class PartInstallation(UppercaseManufacturingMixin, models.Model):
   uppercase_fields = ("name", "notes")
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
   ivt_limits_data = models.JSONField(default=dict, blank=True, editable=False)

   @property
   def location_source(self):
       from .manual_location import location_source
       return location_source(self)
   coordinate_system = models.CharField(max_length=8, choices=COORDINATE_SYSTEMS, blank=True, default="")
   sta = models.CharField(max_length=20, blank=True)
   bl = models.CharField(max_length=20, blank=True)
   wl = models.CharField(max_length=20, blank=True)
   notes = models.TextField(blank=True)
   created_at = models.DateTimeField(auto_now_add=True)
   class Meta:
       constraints = [models.UniqueConstraint(fields=["part", "xml_source_id"], name="unique_part_xml_source_id")]

   @property
   def xml_imported(self):
       return bool(self.xml_source_id or self.xml_source_data)

   @property
   def xml_location_status(self):
       """Trust applies to source data, not a manually edited coordinate or buyoff."""
       if not self.xml_source_data.get("source_verified"):
           return ""
       from django.conf import settings
       from .parts_xml_import import coordinates_for_version, AIRPLANE_VERSION
       try:
           version = self.xml_source_data["conversion"]
           from .location_names import location_version
           matches = location_version(self) == version and (self.sta, self.bl, self.wl) == coordinates_for_version(self.xml_source_data["mid"], version)
       except (KeyError, TypeError, ValueError, OverflowError):
           matches = False
       if not matches:
           return "Verified XML source · location coordinates changed; review needed."
       if version == AIRPLANE_VERSION or settings.RM_BOOM_CONVERSION_VALIDATED:
           return "Verified XML location"
       return "Verified XML source · coordinate conversion provisional."

   def __str__(self):
       return f"{self.part.part_number} - {self.name}"

   
class DrawingReference(UppercaseManufacturingMixin, models.Model):
   uppercase_fields = ("dwg", "sht", "rev", "note")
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

class InstallationRequirement(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("note",)
    part = models.ForeignKey(
        Part, on_delete=models.CASCADE, related_name="requirements"
    )
    requirement_type = models.CharField(
        max_length=10, choices=INSTALLATION_REQUIREMENTS
    )
    note = models.TextField(blank=True)  # <-- Add this

    def __str__(self):
        return f"{self.part.part_number} - {self.get_requirement_type_display()}"


class DataCollectTemplate(UppercaseManufacturingMixin, models.Model):
    """Local worksheet format; never an engineering instruction or official record."""
    uppercase_fields = ("format_reference", "field_labels")

    requirement_type = models.CharField(
        max_length=10, choices=INSTALLATION_REQUIREMENTS, unique=True,
    )
    format_reference = models.CharField(
        max_length=200, blank=True,
        help_text="Source or version of the reviewed MESCI data collect format; not engineering authority.",
    )
    field_labels = models.TextField(
        blank=True, max_length=4000,
        help_text="One field label per line, in MESCI order. Do not enter actual measurements, dates, material IDs, or other job-specific values.",
    )
    note_only = models.BooleanField(
        default=False, help_text="Select only when the reviewed format intentionally has no collection fields.",
    )
    active = models.BooleanField(
        default=False, help_text="Enable for worksheets only after reviewing the format against MESCI.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["requirement_type"]
        verbose_name = "data collect template"

    @property
    def labels(self):
        return [line.strip() for line in self.field_labels.splitlines() if line.strip()]

    def clean(self):
        super().clean()
        errors = {}
        if len(self.labels) > 40 or any(len(label) > 120 for label in self.labels):
            errors["field_labels"] = "Use at most 40 field labels, each no longer than 120 characters."
        if self.note_only and self.labels:
            errors["note_only"] = "A note-only format cannot also define collection fields."
        if self.active:
            if not self.format_reference.strip():
                errors["format_reference"] = "Identify the reviewed MESCI format before enabling it."
            if not self.labels and not self.note_only:
                errors["field_labels"] = "Enter the reviewed field labels or explicitly select note-only."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.get_requirement_type_display()


class PlanningRequest(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("job_number", "notes")
    job_number = models.CharField(
        max_length=10,
        blank=True,
        help_text="User-entered job number to help planning identify the job.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    parts = models.ManyToManyField(Part)


class PlanningRequestItem(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("operation",)
    planning_request = models.ForeignKey(
        PlanningRequest, on_delete=models.CASCADE, related_name="items"
    )
    part = models.ForeignKey(Part, on_delete=models.CASCADE)
    operation = models.CharField(max_length=10)  # User provided

    def __str__(self):
        return f"WO {self.planning_request.job_number} - Op {self.operation} - Part {self.part.part_number}"


class RemovalPackage(UppercaseManufacturingMixin, models.Model):
    """A reusable grouping of historical reference records, not a removal sequence."""
    uppercase_fields = ("name", "keywords", "description")
    name = models.CharField(max_length=100)
    keywords = models.CharField(max_length=240, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    parts = models.ManyToManyField(Part, through="RemovalPackageMember",
                                   related_name="removal_packages")
    connectors = models.ManyToManyField("Connector", through="RemovalPackageConnectorMember", related_name="removal_packages")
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


class RemovalPackageRevision(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("name", "keywords", "description")
    package = models.ForeignKey(RemovalPackage, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    keywords = models.CharField(max_length=240, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    part_numbers = models.JSONField(default=list)
    connector_ids = models.JSONField(default=list)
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

class Connector(UppercaseManufacturingMixin, models.Model):
    """A distinct equipment reference, with its own single physical location."""
    uppercase_fields = ("notes", "deletion_reason")
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connector_id = models.CharField(max_length=64, unique=True)
    mating_part_number = models.CharField("M/W part number", max_length=64, blank=True, db_index=True)
    coordinate_system = models.CharField(max_length=8, choices=COORDINATE_SYSTEMS)
    sta = models.CharField(max_length=20)
    bl = models.CharField(max_length=20)
    wl = models.CharField(max_length=20)
    notes = models.TextField(blank=True)
    deletion_reason = models.TextField(blank=True)
    deletion_flagged_at = models.DateTimeField(null=True, blank=True)
    xml_source_data = models.JSONField(default=dict, blank=True, editable=False)
    ivt_limits_data = models.JSONField(default=dict, blank=True, editable=False)

    @property
    def location_source(self):
        from .manual_location import location_source
        return location_source(self)
    hirf_status = models.CharField(max_length=20, choices=[("incomplete", "Check incomplete"), ("found", "Found in reference"),
        ("not_confirmed", "Not confirmed"), ("review", "Administrator review")], default="incomplete", editable=False)
    hirf_evidence = models.JSONField(default=dict, blank=True, editable=False)

    class Meta:
        ordering = ["connector_id"]

    @property
    def xml_imported(self):
        return bool(self.xml_source_data)

    @property
    def description(self):
        return f"{self.connector_id} CONNECTOR"

    @property
    def mesci_description(self):
        label = f"CONNECTOR {self.connector_id}"
        return f"{label} M/W {self.mating_part_number}" if self.mating_part_number else label

    @property
    def mating_part(self):
        if self.mating_part_number:
            return Part.objects.filter(part_number__iexact=self.mating_part_number).first()
        return None

    def save(self, *args, **kwargs):
        self.connector_id = self.connector_id.strip().upper()
        self.mating_part_number = self.mating_part_number.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.connector_id


class ConnectorDrawing(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("dwg", "sht", "rev", "note")
    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="drawing_refs")
    dwg = models.CharField(max_length=50)
    sht = models.CharField(max_length=20, blank=True)
    rev = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["connector", "dwg", "sht", "rev"],
                                                name="unique_connector_drawing")]


class ConnectorRequirement(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("note",)
    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="requirements")
    requirement_type = models.CharField(max_length=10, choices=[("BOND", "BOND"), ("TORQUE", "TORQUE"), ("HIRF", "HIRF"), ("OTHER", "OTHER")])
    note = models.TextField(blank=True)
    automatic = models.BooleanField(default=False, editable=False)

class RemovalPackageConnectorMember(models.Model):
    package = models.ForeignKey(RemovalPackage, on_delete=models.CASCADE, related_name="connector_members")
    connector = models.ForeignKey(Connector, on_delete=models.PROTECT, related_name="package_memberships")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["package", "connector"], name="unique_removal_package_connector")]

class HIRFReference(UppercaseManufacturingMixin, models.Model):
    uppercase_fields = ("drawing", "sheet", "revision")
    coordinate_system = models.CharField(max_length=8, choices=COORDINATE_SYSTEMS, primary_key=True)
    drawing = models.CharField(max_length=64)
    sheet = models.CharField(max_length=20)
    revision = models.CharField(max_length=20)
    filename = models.CharField(max_length=255)
    digest = models.CharField(max_length=64)
    pdf_data = models.BinaryField(editable=False)
    pages = models.JSONField(default=list, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_coordinate_system_display()} HIRF — {self.drawing} SHT {self.sheet} REV {self.revision}"

