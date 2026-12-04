from datetime import date

from django import forms
from django.forms.models import ModelChoiceIterator
from django.utils import timezone

from .models import Consent, Sex, Sport, Subject, Team
from .services import FORM_CONSENTS


class _FocusIterator(ModelChoiceIterator):
    """Sporty a jiná zaměření ve dvou skupinách – skupiny jen, když nějaké jiné zaměření je."""

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ("", self.field.empty_label)
        items = list(self.queryset)
        if all(item.is_sport for item in items):
            yield from (self.choice(item) for item in items)
            return
        for label, is_sport in (("Sporty", True), ("Jiná zaměření", False)):
            group = [self.choice(item) for item in items if item.is_sport == is_sport]
            if group:
                yield (label, group)


class FocusChoiceField(forms.ModelChoiceField):
    """Výběr zaměření sportovce (sport, nebo jiné zaměření)."""

    iterator = _FocusIterator


class SubjectForm(forms.Form):
    first_name = forms.CharField(label="Jméno", max_length=100)
    last_name = forms.CharField(label="Příjmení", max_length=100)
    birth_date = forms.DateField(label="Datum narození",
                                 widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    sex = forms.ChoiceField(label="Pohlaví", choices=Sex.choices, widget=forms.RadioSelect)
    sport = FocusChoiceField(label="Sport nebo zaměření", queryset=Sport.objects.none(),
                             required=False, empty_label="— vyberte —",
                             help_text="Jiné zaměření (např. kondice a zdraví) pro rekreanty bez "
                                       "sportu; podle zaměření se vybírá baterie testů.")
    new_sport = forms.CharField(label="nebo nový sport", max_length=100, required=False)
    team = forms.ModelChoiceField(label="Tým", queryset=Team.objects.none(), required=False,
                                  empty_label="— bez týmu —",
                                  help_text="Skupina sportovců jednoho sportu; týmy zakládá "
                                            "správce v Nastavení → Pracoviště a týmy.")
    category = forms.CharField(label="Kategorie", max_length=60, required=False,
                               help_text="Např. dorost. Podle ní se vybírá baterie testů.")
    level = forms.ChoiceField(label="Úroveň", choices=Subject.Level.choices,
                              initial=Subject.Level.TRAINED)
    dominant_side = forms.ChoiceField(label="Dominantní strana", required=False,
                                      choices=[("", "neuvedeno"), ("L", "levá"), ("R", "pravá")])
    email = forms.EmailField(label="E-mail", required=False)
    phone = forms.CharField(label="Telefon", max_length=40, required=False)
    note = forms.CharField(label="Poznámka", required=False,
                           widget=forms.Textarea(attrs={"rows": 2}),
                           help_text="Provozní poznámka. Nikdy diagnózy ani zdravotní údaje.")
    consents = forms.MultipleChoiceField(
        label="Souhlasy", required=False, widget=forms.CheckboxSelectMultiple,
        choices=[(s.value, s.label) for s in FORM_CONSENTS],
        initial=[Consent.Scope.TESTING, Consent.Scope.LONGITUDINAL])
    confirm_duplicate = forms.BooleanField(required=False)

    # Šifrovaná identita: vidí a upravuje ji jen účet s oprávněním „Jména sportovců“.
    IDENTITY_FIELDS = ("first_name", "last_name", "birth_date", "email", "phone",
                       "confirm_duplicate")

    def __init__(self, *args, sports=None, teams=None, identity=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.identity = identity
        if not identity:
            for name in self.IDENTITY_FIELDS:
                self.fields.pop(name)
        self.fields["sport"].queryset = sports if sports is not None else Sport.objects.none()
        self.fields["team"].queryset = teams if teams is not None else Team.objects.none()
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.RadioSelect, forms.CheckboxSelectMultiple,
                                             forms.CheckboxInput)):
                field.widget.attrs.setdefault("class", "input mt-1")
        if identity:
            self.fields["first_name"].widget.attrs["autofocus"] = True

    def clean_team(self):
        team, sport = self.cleaned_data.get("team"), self.cleaned_data.get("sport")
        if team and sport and team.sport_id != sport.pk:
            raise forms.ValidationError(f"Tým {team.name} patří ke sportu {team.sport.name}.")
        return team

    def clean_birth_date(self):
        value = self.cleaned_data["birth_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("Datum narození je v budoucnosti.")
        if value < date(1900, 1, 1):
            raise forms.ValidationError("Zkontrolujte rok narození.")
        return value
