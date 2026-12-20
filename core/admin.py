from django.contrib import admin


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
