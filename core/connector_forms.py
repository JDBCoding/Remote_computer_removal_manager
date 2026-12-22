from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from .location_names import coordinate_tuple
from .models import Connector, ConnectorDrawing, ConnectorRequirement


from .manual_location import LimitsModelForm


class ConnectorForm(LimitsModelForm):
    def __init__(self, *args, allow_imported_location_edit=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.coordinates_locked = self.instance.xml_imported and not allow_imported_location_edit
        if self.coordinates_locked:
            for name in ("coordinate_system", "sta", "bl", "wl"):
                self.fields[name].disabled = True
        self.setup_limits()

    class Meta:
        model = Connector
        fields = ["connector_id", "mating_part_number", "coordinate_system", "sta", "bl", "wl", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def clean_connector_id(self):
        number = self.cleaned_data["connector_id"].strip().upper()
        if not number or len(number) > 64:
            raise forms.ValidationError("Enter a connector ID of up to 64 characters.")
        if Connector.objects.filter(connector_id__iexact=number).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This connector ID already exists.")
        return number

    def clean_mating_part_number(self):
        number = self.cleaned_data["mating_part_number"].strip().upper()
        if len(number) > 64:
            raise forms.ValidationError("Enter a part number of up to 64 characters.")
        return number

    def clean(self):
        data = super().clean()
        if all(axis in data for axis in ("sta", "bl", "wl")) and coordinate_tuple([data[axis] for axis in ("sta", "bl", "wl")]) is None:
            raise forms.ValidationError("Enter valid numeric STA, BL and WL coordinates.")
        return data


class ConnectorDrawingForm(forms.ModelForm):
    class Meta:
        model = ConnectorDrawing
        fields = ["dwg", "sht", "rev", "note"]

    def clean_dwg(self):
        return self.cleaned_data["dwg"].strip().upper()


ConnectorDrawingFormSet = inlineformset_factory(Connector, ConnectorDrawing, form=ConnectorDrawingForm,
                                                extra=1, can_delete=True, max_num=100, validate_max=True)
class ConnectorRequirementSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        submitted = sum(form.cleaned_data.get("requirement_type") == "HIRF" and not form.cleaned_data.get("DELETE")
                        for form in self.forms)
        automated = 0 if self.instance._state.adding else self.instance.requirements.filter(requirement_type="HIRF", automatic=True).count()
        if submitted + automated > 1:
            raise forms.ValidationError("A HIRF requirement is already recorded for this connector.")


class ConnectorRequirementForm(forms.ModelForm):
    class Meta:
        model = ConnectorRequirement
        fields = ["requirement_type", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # New HIRF entries come from the reference lookup. Keep existing
        # manually recorded entries editable rather than silently discarding them.
        if self.instance._state.adding:
            field = self.fields["requirement_type"]
            field.choices = [(value, label) for value, label in field.choices if value != "HIRF"]


ConnectorRequirementFormSet = inlineformset_factory(Connector, ConnectorRequirement, form=ConnectorRequirementForm, formset=ConnectorRequirementSet,
    fields=["requirement_type", "note"], extra=1, can_delete=True, max_num=100, validate_max=True)


