from django import forms
from .models import Part, PartInstallation, DrawingReference, InstallationRequirement, PlanningRequestItem, PlanningRequest
from django.forms import modelformset_factory, inlineformset_factory, BaseInlineFormSet


class PartForm(forms.ModelForm):
   def __init__(self, *args, **kwargs):
       super().__init__(*args, **kwargs)
       if not self.instance._state.adding:
           self.fields['part_number'].disabled = True

   def clean_part_number(self):
       return self.cleaned_data['part_number'].strip().upper()

   class Meta:
       model = Part
       fields = [
           "part_number",
           "description",
           "notes",
       ]
       widgets = {
           "part_number": forms.TextInput(
               attrs={"class": "form-control"}
           ),
           "description": forms.Textarea(
               attrs={
                   "class": "form-control",
                   "rows": 1
               }
           ),
           "notes": forms.Textarea(
               attrs={
                   "class": "form-control",
                   "rows": 3
               }
           ),
       }
        
class PartEditForm(PartForm):
   # A requested number is not a model field in this edit form. ModelForm must
   # never mutate the existing primary key during validation or save().
   part_number = forms.CharField(max_length=Part._meta.get_field("part_number").max_length,
                                 widget=forms.TextInput(attrs={"class": "form-control"}))

   class Meta(PartForm.Meta):
       fields = ["description", "notes"]

   def __init__(self, *args, **kwargs):
       super().__init__(*args, **kwargs)
       self.fields["part_number"].disabled = False
       self.initial.setdefault("part_number", self.instance.pk)

   def clean_part_number(self):
       number = super().clean_part_number()
       if len(number) > self.fields["part_number"].max_length:
           raise forms.ValidationError("The corrected part number is too long.")
       if number != self.instance.pk and "/" in number:
           raise forms.ValidationError("A part number cannot contain a slash.")
       if Part.objects.filter(part_number__iexact=number).exclude(pk=self.instance.pk).exists():
           raise forms.ValidationError("This part number already exists. No records were merged.")
       return number


from .manual_location import LimitsModelForm


class PartInstallationForm(LimitsModelForm):
   def __init__(self, *args, allow_imported_location_edit=False, **kwargs):
       super().__init__(*args, **kwargs)
       from .ivt import location_frame
       self.initial["coordinate_system"] = location_frame(self.instance)
       self.coordinates_locked = self.instance.xml_imported and not allow_imported_location_edit
       if self.coordinates_locked:
           for name in ("coordinate_system", "sta", "bl", "wl"):
               self.fields[name].disabled = True
       elif self.is_bound and self.add_prefix("coordinate_system") not in self.data:
           self.fields["coordinate_system"].disabled = True
       self.setup_limits()

   def clean_coordinate_system(self):
       # Older XML imports infer their frame from metadata. Show the inferred
       # frame, but don't populate or change the stored field on a locked edit.
       if self.coordinates_locked:
           return self.instance.coordinate_system
       return self.cleaned_data["coordinate_system"]

   class Meta:
       model = PartInstallation
       fields = ["name", "coordinate_system", "sta", "bl", "wl", "notes"]
       help_texts = {"name": "Optional. Directional names are calculated automatically when coordinates distinguish locations."}
       widgets = {
           "name": forms.TextInput(attrs={"class": "form-control"}),
           "sta": forms.TextInput(attrs={"class": "form-control"}),
           "bl": forms.TextInput(attrs={"class": "form-control"}),
           "wl": forms.TextInput(attrs={"class": "form-control"}),
           "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
       }

class CreatePartLocationForm(PartInstallationForm):
   def add_prefix(self, field_name):
       return f"{self.prefix}_{field_name}" if self.prefix else field_name


class DrawingReferenceForm(forms.ModelForm):
   class Meta:
       model = DrawingReference
       fields = ["dwg", "sht", "rev", "note"]
       widgets = {
           "dwg": forms.TextInput(attrs={"class": "form-control"}),
           "sht": forms.TextInput(attrs={"class": "form-control"}),
           "rev": forms.TextInput(attrs={"class": "form-control"}),
           "note": forms.TextInput(attrs={"class": "form-control"}),
       }
       
class PrimaryDrawingReferenceForm(forms.ModelForm):
  class Meta:
      model = DrawingReference
      fields = ["dwg", "sht", "rev", "note"]
      widgets = {
          "dwg": forms.TextInput(attrs={"class": "form-control"}),
          "sht": forms.TextInput(attrs={"class": "form-control"}),
          "rev": forms.TextInput(attrs={"class": "form-control"}),
          "note": forms.TextInput(attrs={"class": "form-control"}),
      }
  def __init__(self, *args, **kwargs):
      super().__init__(*args, **kwargs)
      for field in self.fields.values():
          field.required = False

class PartInstallationEditSet(BaseInlineFormSet):
   def add_fields(self, form, index):
       super().add_fields(form, index)
       if form.coordinates_locked and "DELETE" in form.fields:
           form.fields["DELETE"].disabled = True


PartInstallationFormSet = inlineformset_factory(
   Part,
   PartInstallation,
   form=PartInstallationForm,
   formset=PartInstallationEditSet,
   extra=0,
   can_delete=True,
)

PartInstallationCreateFormSet = inlineformset_factory(
   Part,
   PartInstallation,
   form=PartInstallationForm,
   extra=1,
   can_delete=False,
)

DrawingReferenceFormSet = inlineformset_factory(
   PartInstallation,
   DrawingReference,
   form=DrawingReferenceForm,
   extra=1,
   can_delete=True,
)


class InstallationRequirementForm(forms.ModelForm):
   class Meta:
       model = InstallationRequirement
       fields = ["requirement_type", "note"]
       widgets = {
           "requirement_type": forms.Select(attrs={"class": "form-select"}),
           "note": forms.Textarea(attrs={"class": "form-control", "rows": 2}),  # ← reduce rows here
       }


class InstallationRequirementCreateForm(forms.ModelForm):
    class Meta:
        model = InstallationRequirement
        fields = ["requirement_type", "note"]


# Create a formset for InstallationRequirement
InstallationRequirementFormSet = inlineformset_factory(
   Part,
   InstallationRequirement,
   form=InstallationRequirementForm,
   extra=1,
   can_delete=True
)


class PlanningRequestForm(forms.ModelForm):
    class Meta:
        model = PlanningRequest
        fields = ["job_number"]


class PlanningRequestItemForm(forms.ModelForm):
    class Meta:
        model = PlanningRequestItem
        fields = ["part", "operation"]


PlanningRequestItemFormSet = modelformset_factory(
    PlanningRequestItem,
    fields=("part", "operation"),
    extra=3,  # show 3 items by default; adjust as needed
)

class UnifiedRemovalForm(forms.Form):
    LOG_TYPE_CHOICES = [
        ('AP', 'Airplane'),
        ('BOOM', 'BOOM')
    ]
    widget=forms.HiddenInput()

    log_type = forms.ChoiceField(choices=LOG_TYPE_CHOICES)
    ncr_number = forms.CharField(max_length=50)
    job_number = forms.CharField(max_length=50)
    log_operation = forms.CharField(max_length=100)
    part_number = forms.ModelChoiceField(
        queryset=Part.objects.all(), label="Part Number", widget=forms.Select(attrs={
            'id': 'id_part_number',
            'class': 'form-select'
            }),
    )
    description = forms.CharField(widget=forms.TextInput(attrs={
        'id': 'id_description',
        'readonly': 'readonly',
        'class': 'form-control'
        }),
    )
    comments = forms.CharField(widget=forms.Textarea, required=False)
    is_closed = forms.BooleanField(required=False)



