from django.contrib import admin, messages
from django.urls import path
from .admin_xml import xml_import_view
from .feedback import feedback_configuration, send_feedback_email, DeliveryUncertain


def superuser_only(request):
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = superuser_only
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement, SoftwareFeedback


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

    def import_xml(self, request):
        return xml_import_view(self, request)

    list_display = ("part_number", "description", "deletion_flagged_at", "deletion_notified_at")
    list_filter = ("deletion_flagged_at",)
    readonly_fields = ("deletion_reason", "deletion_flagged_at", "deletion_notified_at")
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
