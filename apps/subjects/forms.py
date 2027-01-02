from datetime import date

from django import forms
from django.forms.models import ModelChoiceIterator
from django.utils import timezone

from apps.catalog.models import TestKind

from .models import Consent, Sex, Sport, Subject, Team
from .services import FORM_CONSENTS

# podepsaný souhlas: druh souboru podle obsahu, ne podle přípony (otevírá se v prohlížeči)
SCANS = ((b"%PDF-", ".pdf"), (b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"))
MAX_SCAN_MB = 20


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
    """Výběr zaměření klienta (sport, nebo jiné zaměření)."""

    iterator = _FocusIterator


class SubjectForm(forms.Form):
    """
    Údaje klienta. ``visible`` = vidí ho pak účet, který ho ukládá? (access.would_see).
    ``unnamed`` = klient vedený jen pod kódem: jméno a narození nejsou povinné, ale vyplní se
    všechno, nebo nic. ``new_sport`` = účet smí založit nový sport.
    """

    first_name = forms.CharField(label="Jméno", max_length=100)
    last_name = forms.CharField(label="Příjmení", max_length=100)
    birth_date = forms.DateField(label="Datum narození",
                                 widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    sex = forms.ChoiceField(label="Pohlaví", choices=Sex.choices, widget=forms.RadioSelect)
    sport = FocusChoiceField(label="Sport nebo zaměření", queryset=Sport.objects.none(),
                             required=False, empty_label="— bez sportu —",
                             help_text="Jiné zaměření (např. kondice a zdraví) pro rekreanty bez "
                                       "sportu; podle zaměření se vybírá balíček testů.")
    products = forms.ModelMultipleChoiceField(
        label="Produkty", queryset=TestKind.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Na co klient přichází. Sport mít nemusí. V prvním testovacím dni budou "
                  "vybrané předem.")
    new_sport = forms.CharField(label="nebo nový sport", max_length=100, required=False)
    team = forms.ModelChoiceField(label="Tým", queryset=Team.objects.none(), required=False,
                                  empty_label="— bez týmu —",
                                  help_text="Skupina klientů jednoho sportu; týmy zakládá "
                                            "správce v Nastavení → Pracoviště.")
    category = forms.CharField(label="Kategorie", max_length=60, required=False,
                               help_text="Např. dorost. Podle ní se vybírá balíček testů.")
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
    consent_document = forms.FileField(
        label="Podepsaný souhlas", required=False,
        widget=forms.FileInput(attrs={"accept": "application/pdf,image/jpeg,image/png"}),
        help_text="PDF nebo fotka, přiloží se k zaškrtnutým souhlasům")
    confirm_duplicate = forms.BooleanField(required=False)

    # Šifrovaná identita: vidí a upravuje ji jen účet s oprávněním „Jména klientů“. Podepsaný
    # souhlas k ní patří, je na něm jméno a podpis.
    IDENTITY_FIELDS = ("first_name", "last_name", "birth_date", "email", "phone",
                       "consent_document", "confirm_duplicate")

    def __init__(self, *args, sports=None, teams=None, products=None, identity=True,
                 visible=None, unnamed=False, new_sport=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.identity, self.visible, self.unnamed = identity, visible, unnamed
        if not identity:
            for name in self.IDENTITY_FIELDS:
                self.fields.pop(name)
        elif unnamed:
            for name in ("first_name", "last_name", "birth_date"):
                self.fields[name].required = False
        if not new_sport:
            self.fields.pop("new_sport")
        self.fields["sport"].queryset = sports if sports is not None else Sport.objects.none()
        self.fields["team"].queryset = teams if teams is not None else Team.objects.none()
        if products is None:
            self.fields.pop("products")
        else:
            self.fields["products"].queryset = products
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

    def clean(self):
        data = super().clean()
        named = [name for name in ("first_name", "last_name", "birth_date") if data.get(name)]
        if self.unnamed and (named or data.get("email") or data.get("phone")):
            for name in ("first_name", "last_name", "birth_date"):
                if name not in named and name not in self.errors:
                    self.add_error(name, "Doplňte, nebo nechte jméno, příjmení, datum narození "
                                         "i kontakt prázdné.")
        if data.get("consent_document") and not data.get("consents"):
            self.add_error("consent_document", "Zaškrtněte, k čemu podepsaný souhlas je.")
        team = data.get("team")
        if team is not None and data.get("sport") is None and not data.get("new_sport"):
            data["sport"] = team.sport               # tým patří ke sportu, nemusí se psát dvakrát
        if chosen := list(data.get("products") or ()):          # modul se měří se svým produktem
            data["products"] = [*chosen, *{k.parent for k in chosen if k.parent_id} - {*chosen}]
        # účet, který vidí jen některé klienty, by si jinak klienta uložením sám ztratil
        if (self.visible is not None and not self.errors and not data.get("new_sport")
                and not self.visible(sport=data.get("sport"), team=team,
                                     products=data.get("products") or ())):
            self.add_error(None, "Takového klienta byste pak neviděli. Vyberte mu sport, produkt "
                                 "nebo tým, který máte ve svém přístupu.")
        return data

    def clean_consent_document(self):
        upload = self.cleaned_data["consent_document"]
        if upload is None:
            return None
        if upload.size > MAX_SCAN_MB * 1024 * 1024:
            raise forms.ValidationError(f"Soubor je větší než {MAX_SCAN_MB} MB.")
        head = upload.read(8)
        upload.seek(0)
        kind = next((ext for magic, ext in SCANS if head.startswith(magic)), None)
        if kind is None:
            raise forms.ValidationError("Podepsaný souhlas nahrajte jako PDF nebo fotku "
                                        "(JPG, PNG).")
        upload.name = f"souhlas{kind}"          # v původním názvu bývá jméno klienta
        return upload

    def clean_birth_date(self):
        value = self.cleaned_data["birth_date"]
        if value is None:                       # klient vedený jen pod kódem
            return None
        if value > timezone.localdate():
            raise forms.ValidationError("Datum narození je v budoucnosti.")
        if value < date(1900, 1, 1):
            raise forms.ValidationError("Zkontrolujte rok narození.")
        return value
