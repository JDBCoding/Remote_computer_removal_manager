from django.contrib import admin


def superuser_only(request):
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = superuser_only
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement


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
