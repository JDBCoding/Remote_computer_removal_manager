from django.contrib import admin, messages
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from .admin_xml import xml_import_view
from .location_names import refresh_location_names
from .feedback import feedback_configuration, send_feedback_email, DeliveryUncertain


def superuser_only(request):
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = superuser_only
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement, SoftwareFeedback, Connector, ConnectorDrawing, ConnectorRequirement, HIRFReference, DataCollectTemplate


class RequirementInline(admin.TabularInline):
    model = InstallationRequirement
    extra = 0


class LocationInline(admin.TabularInline):
    model = PartInstallation
    extra = 0


@admin.register(Part)
class PartAdmin(admin.ModelAdmin):
    change_list_template = "admin/core/part/xml_change_list.html"

    def get_urls(self):
        return [path("import-xml/", self.admin_site.admin_view(self.import_xml), name="core_part_import_xml")] + super().get_urls()

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        refresh_location_names(form.instance)

    def import_xml(self, request):
        return xml_import_view(self, request)

    list_display = ("part_number", "description", "deletion_flagged_at", "deletion_notified_at")
    list_filter = ("deletion_flagged_at",)
    readonly_fields = ("deletion_reason", "deletion_flagged_at", "deletion_notified_at")
    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # Django's default admin save cannot safely change a primary key.
        return (*fields, "part_number", "correct_part_number") if obj else fields

    @admin.display(description="Correct part number")
    def correct_part_number(self, obj):
        return format_html('<a href="{}">Edit part number safely</a>', reverse("edit_part", args=[obj.pk]))

    actions = ["dismiss_deletion_flags"]

    @admin.action(description="Dismiss selected deletion flags")
    def dismiss_deletion_flags(self, request, queryset):
        count = queryset.filter(deletion_flagged_at__isnull=False).update(
            deletion_reason="", deletion_flagged_at=None, deletion_notified_at=None)
        self.message_user(request, f"Dismissed {count} deletion flag(s).")
    search_fields = ("part_number", "description")
    inlines = [LocationInline, RequirementInline]


class DrawingInline(admin.TabularInline):
    model = DrawingReference
    extra = 0


@admin.register(PartInstallation)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("part", "name", "sta", "bl", "wl")
    search_fields = ("part__part_number", "name")
    inlines = [DrawingInline]

    def save_model(self, request, obj, form, change):
        old_part = PartInstallation.objects.filter(pk=obj.pk).values_list("part_id", flat=True).first() if change else None
        super().save_model(request, obj, form, change)
        refresh_location_names(obj.part)
        if old_part and old_part != obj.part_id:
            refresh_location_names(Part.objects.get(pk=old_part))

    def delete_model(self, request, obj):
        part = obj.part
        super().delete_model(request, obj)
        refresh_location_names(part)

    def delete_queryset(self, request, queryset):
        parts = list(Part.objects.filter(pk__in=queryset.values("part_id")))
        super().delete_queryset(request, queryset)
        for part in parts:
            refresh_location_names(part)


@admin.register(SoftwareFeedback)
class SoftwareFeedbackAdmin(admin.ModelAdmin):
    actions = ["retry_feedback_email"]
    list_display = ("id", "subject", "category", "status", "email_status", "created_at")
    list_filter = ("status", "category", "email_status", "created_at")
    search_fields = ("subject", "message", "reply_email")
    readonly_fields = ("category", "subject", "message", "reply_email", "email_status", "created_at")
    fields = ("category", "subject", "message", "reply_email", "created_at", "email_status", "status", "admin_notes")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        # Do not overwrite a delivery status that may have changed since the form opened.
        obj.save(update_fields=["status", "admin_notes"])

    @admin.action(description="Send selected unsent feedback emails (check Sent Items first)")
    def retry_feedback_email(self, request, queryset):
        config = feedback_configuration()
        if not config:
            self.message_user(request, "Email delivery is not configured.", messages.WARNING)
            return
        if queryset.count() != 1:
            self.message_user(request, "Select one feedback record at a time.", messages.WARNING)
            return
        feedback = queryset.first()
        # Atomic claim prevents two administrators sending the same record concurrently.
        if not SoftwareFeedback.objects.filter(pk=feedback.pk, email_status__in=["failed", "not_configured"]).update(email_status="pending"):
            self.message_user(request, "Only failed or previously unconfigured messages can be retried. Check Sent Items for pending messages.", messages.WARNING)
            return
        try:
            send_feedback_email(feedback, config)
        except DeliveryUncertain:
            status = "pending"
        except (OSError, ValueError):
            status = "failed"
        else:
            status = "sent"
        SoftwareFeedback.objects.filter(pk=feedback.pk).update(email_status=status)
        self.message_user(request, f"Feedback #{feedback.pk}: {status}.", messages.SUCCESS if status == "sent" else messages.WARNING)

from .connector_forms import ConnectorForm, ConnectorDrawingForm
from .hirf import sync_hirf
from .admin_hirf import upload_reference
from .admin_connector_xml import connector_xml_view


class ConnectorDrawingInline(admin.TabularInline):
    model = ConnectorDrawing
    form = ConnectorDrawingForm
    extra = 0


class ConnectorRequirementInline(admin.TabularInline):
    model = ConnectorRequirement
    extra = 0


class AdminConnectorForm(ConnectorForm):
    # The admin site is restricted to active superusers above.
    def __init__(self, *args, **kwargs):
        kwargs["allow_imported_location_edit"] = True
        super().__init__(*args, **kwargs)


@admin.register(Connector)
class ConnectorAdmin(admin.ModelAdmin):
    change_list_template = "admin/core/connector/change_list.html"

    def get_urls(self):
        return [path("import-xml/", self.admin_site.admin_view(lambda request: connector_xml_view(self, request)),
                     name="core_connector_import_xml")] + super().get_urls()

    form = AdminConnectorForm
    list_display = ("connector_id", "mating_part_number", "coordinate_system", "hirf_status", "deletion_flagged_at")
    list_filter = ("coordinate_system", "deletion_flagged_at", "hirf_status")
    search_fields = ("connector_id", "mating_part_number", "drawing_refs__dwg")
    readonly_fields = ("deletion_flagged_at", "deletion_reason", "hirf_status", "hirf_reference_results")
    inlines = [ConnectorDrawingInline, ConnectorRequirementInline]
    actions = ["dismiss_deletion_flags", "review_keep_hirf"]

    @admin.display(description="HIRF reference results")
    def hirf_reference_results(self, obj):
        if not obj or not obj.hirf_evidence.get("references"):
            return "No reference search results recorded."
        results = format_html_join("", "<div><strong>{}</strong>: {} — {} {}</div>", (
            (category.title(), result.get("state", "").replace("_", " ").title(),
             f"{result['drawing']} SHT {result.get('sheet', '')} REV {result.get('revision', '')}"
             if result.get("drawing") else "",
             "Section: " + ", ".join(entry["section"] for entry in result.get("entries", []))
             if result.get("entries") else "")
            for category, result in obj.hirf_evidence["references"].items()
        ))
        reason = obj.hirf_evidence.get("review_reason")
        if reason:
            return format_html("{}<p><strong>Review:</strong> {}</p>", results, reason.replace("_", " ").title())
        return results

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        sync_hirf(form.instance)

    @admin.action(description="Resolve HIRF review and retain requirement as manually reviewed")
    def review_keep_hirf(self, request, queryset):
        from django.db import transaction
        with transaction.atomic():
            reviewed = queryset.filter(hirf_status="review").exclude(hirf_evidence__has_key="review_reason")
            ConnectorRequirement.objects.filter(connector__in=reviewed, requirement_type="HIRF", automatic=True).update(automatic=False)
            count = reviewed.update(hirf_status="not_confirmed")
        self.message_user(request, f"Retained requirements and resolved {count} review flag(s). Document classification conflicts remain flagged.")

    @admin.action(description="Dismiss selected connector deletion flags")
    def dismiss_deletion_flags(self, request, queryset):
        count = queryset.filter(deletion_flagged_at__isnull=False).update(deletion_reason="", deletion_flagged_at=None)
        self.message_user(request, f"Dismissed {count} connector deletion flag(s).")

@admin.register(HIRFReference)
class HIRFReferenceAdmin(admin.ModelAdmin):
    change_list_template = "admin/core/hirfreference/change_list.html"
    list_display = ("coordinate_system", "drawing", "sheet", "revision", "updated_at")
    fields = ("coordinate_system", "drawing", "sheet", "revision", "filename", "digest", "updated_at")
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).defer("pdf_data", "pages")

    def get_urls(self):
        return [path("upload/", self.admin_site.admin_view(lambda request: upload_reference(self, request)),
                     name="core_hirfreference_upload")] + super().get_urls()

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False



@admin.register(DataCollectTemplate)
class DataCollectTemplateAdmin(admin.ModelAdmin):
    list_display = ("requirement_type", "format_reference", "active", "updated_at")
    list_filter = ("active", "requirement_type")
    readonly_fields = ("updated_at",)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        return (*fields, "requirement_type") if obj else fields
