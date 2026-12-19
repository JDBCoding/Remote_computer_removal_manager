from django.contrib import admin
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement


class RequirementInline(admin.TabularInline):
    model = InstallationRequirement
    extra = 0


class LocationInline(admin.TabularInline):
    model = PartInstallation
    extra = 0


@admin.register(Part)
class PartAdmin(admin.ModelAdmin):
    list_display = ("part_number", "description")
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
