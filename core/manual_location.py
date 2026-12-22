"""Manual IVT bounding-box entry; independent of XML source metadata."""
from decimal import Decimal, InvalidOperation
import re
from django import forms
from .location_names import coordinate_tuple

AXES = ("sta", "bl", "wl")
LIMITS = tuple(f"{axis}_{end}" for axis in AXES for end in ("min", "max"))


def parse_xyz_extents(text):
    """IVT order: X min, X max, Y min, Y max, Z min, Z max."""
    tokens = [token.strip() for token in text.split(",")]
    if len(tokens) != 6 or any(not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", token) for token in tokens):
        raise ValueError("Paste exactly six comma-separated numeric XYZ extents in IVT order.")
    return dict(zip(LIMITS, tokens))


def calculate_limits(values, source_frame, target_frame):
    if source_frame not in ("airplane", "boom") or target_frame not in ("airplane", "boom"):
        raise ValueError("Select the IVT limits frame and the saved coordinate system.")
    if source_frame == "boom" and target_frame == "airplane":
        raise ValueError("For an airplane location, enter airplane limits.")
    numbers = {}
    for key in LIMITS:
        raw = str(values.get(key, "")).strip()
        if not raw or len(raw) > 40:
            raise ValueError("Enter all six numeric IVT limits.")
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise ValueError("Enter all six numeric IVT limits.")
        if not value.is_finite() or abs(value) > 10**12:
            raise ValueError("Enter finite IVT limits within the supported range.")
        numbers[key] = value
    for axis in AXES:
        if numbers[axis + "_min"] > numbers[axis + "_max"]:
            raise ValueError("Each minimum must be less than or equal to its maximum.")
    midpoint = tuple((numbers[a + "_min"] + numbers[a + "_max"]) / 2 for a in AXES)
    from .parts_xml_import import boom_coordinates, format_coordinates
    point = (boom_coordinates(tuple(map(float, midpoint))) if source_frame != target_frame
             else format_coordinates(tuple(map(float, midpoint))))
    return point, {"limits": {key: str(value) for key, value in numbers.items()},
                   "source_frame": source_frame, "target_frame": target_frame,
                   "coordinates": list(point)}


def current_limits(instance):
    data = instance.ivt_limits_data or {}
    if (data.get("target_frame") == instance.coordinate_system
            and data.get("coordinates") == [instance.sta, instance.bl, instance.wl]
            and all(key in data.get("limits", {}) for key in LIMITS)):
        return data
    return {}


def location_source(instance):
    if current_limits(instance) and not instance.xml_imported:
        return "IVT CALCULATED"
    if instance.xml_imported:
        return "XML SOURCE"
    return "MANUAL ENTRY"


class LimitsModelForm(forms.ModelForm):
    def setup_limits(self):
        saved = current_limits(self.instance) if not self.instance.xml_imported else {}
        self.fields["location_method"] = forms.ChoiceField(
            choices=[("direct", "DIRECT ENTRY"), ("limits", "IVT LIMITS")], required=False,
            initial="limits" if saved else "direct")
        self.fields["limits_frame"] = forms.ChoiceField(
            choices=[("airplane", "AIRPLANE / TRUE XYZ"), ("boom", "BOOM STA/BL/WL")],
            required=False, initial=saved.get("source_frame", "airplane"))
        self.fields["xyz_extents"] = forms.CharField(
            required=False, max_length=300,
            initial=", ".join(saved["limits"][key] for key in LIMITS) if saved else "",
            widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "X MIN, X MAX, Y MIN, Y MAX, Z MIN, Z MAX", "autocomplete": "off"}))
        for key in LIMITS:
            self.fields[key] = forms.CharField(required=False, max_length=40,
                initial=saved.get("limits", {}).get(key, ""),
                widget=forms.TextInput(attrs={"inputmode": "decimal"}))
        if self.coordinates_locked or self.instance.xml_imported:
            # Imported source records retain their existing correction workflow.
            for key in ("location_method", "limits_frame", "xyz_extents", *LIMITS):
                self.fields[key].disabled = True
        elif self.is_bound and self.data.get(self.add_prefix("location_method")) == "limits":
            for axis in AXES:
                self.fields[axis].required = False

    def clean(self):
        data = super().clean()
        if self.coordinates_locked or self.instance.xml_imported:
            return data
        method = data.get("location_method")
        if method == "limits":
            try:
                # Old clients can still submit six separate values; a submitted
                # paste field is authoritative, even when empty or malformed.
                values = (parse_xyz_extents(data.get("xyz_extents", ""))
                          if self.add_prefix("xyz_extents") in self.data else data)
                point, metadata = calculate_limits(values, data.get("limits_frame"), data.get("coordinate_system"))
            except ValueError as exc:
                raise forms.ValidationError(str(exc))
            for axis, value in zip(AXES, point):
                data[axis] = value
            self.instance.ivt_limits_data = metadata
        elif method == "direct":
            self.instance.ivt_limits_data = {}
        elif any(axis in data and data[axis] != getattr(self.instance, axis) for axis in AXES) or (
                "coordinate_system" in data and data["coordinate_system"] != self.instance.coordinate_system):
            self.instance.ivt_limits_data = {}
        return data
