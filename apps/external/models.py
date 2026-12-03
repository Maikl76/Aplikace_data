"""
Šev pro AKESO.

Data tečou JEDNÍM směrem: FTVS vydá zprávu, AKESO si ji zařadí do
dokumentace. FTVS nikdy nedrží zdravotnická data – žádné diagnózy,
žádné nálezy MRI.

Tahle tabulka je jediná výjimka a záměrně minimální: neukládá NÁLEZ,
jen PROVOZNÍ DŮSLEDEK (je / není omezení zátěže a nepovinně kde – např.
levé koleno, aby ho laboratoř viděla na postavě). To stačí jako pojistka,
aby aplikace nedoporučila plyometrii sportovci s omezením, a přitom
o zdravotním stavu neví nic.
"""

from django.db import models
from django.utils import timezone

from apps.catalog.models import BodyRegion
from apps.core.models import TimeStampedModel

# Oblasti bez strany (na postavě uprostřed).
CENTER_REGIONS = (BodyRegion.HEAD, BodyRegion.TRUNK, BodyRegion.BACK)


class ExternalExam(TimeStampedModel):
    class ExamType(models.TextChoices):
        MEDICAL = "medical", "Lékařská prohlídka"
        IMAGING = "imaging", "Zobrazovací vyšetření"
        LAB = "lab", "Laboratorní vyšetření"
        OTHER = "other", "Jiné"

    class Restriction(models.TextChoices):
        NONE = "none", "Bez omezení"
        PARTIAL = "partial", "Částečné omezení"
        FULL = "full", "Plné omezení zátěže"
        UNKNOWN = "unknown", "Neuvedeno"

    class BodySide(models.TextChoices):
        LEFT = "L", "levá"
        RIGHT = "R", "pravá"
        BOTH = "B", "obě strany"

    subject = models.ForeignKey("subjects.Subject", verbose_name="sportovec",
                                on_delete=models.CASCADE, related_name="external_exams")
    exam_type = models.CharField("typ vyšetření", max_length=12, choices=ExamType.choices)
    date = models.DateField("datum")
    provider = models.CharField("poskytovatel", max_length=120, default="AKESO")
    external_reference = models.CharField("externí reference", max_length=120, blank=True,
                                          help_text="Identifikátor u poskytovatele. "
                                                    "Nikdy ne obsah nálezu.")
    load_restriction = models.CharField("omezení zátěže", max_length=10,
                                        choices=Restriction.choices,
                                        default=Restriction.UNKNOWN)
    restriction_valid_until = models.DateField("omezení platí do", null=True, blank=True)
    body_region = models.CharField(
        "kde omezit", max_length=12, choices=BodyRegion.choices, blank=True,
        help_text="Nepovinné: kterou část těla omezení týká (např. koleno) – laboratoř ji "
                  "uvidí na postavě. Bez diagnózy a bez nálezu.")
    body_side = models.CharField("strana", max_length=1, choices=BodySide.choices, blank=True,
                                 help_text="U končetin a ramen; trup, záda a hlava stranu nemají.")
    note = models.CharField("provozní poznámka", max_length=255, blank=True,
                            help_text="Bez diagnóz a bez popisu nálezu.")

    class Meta:
        verbose_name = "externí vyšetření"
        verbose_name_plural = "externí vyšetření"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.subject.code} – {self.get_exam_type_display()} {self.date:%d.%m.%Y}"

    @property
    def place(self) -> str:
        """„levé koleno“ / „obě kolena“ – kde omezení platí, čitelně; bez oblasti prázdné."""
        if not self.body_region:
            return ""
        label = self.get_body_region_display()
        if self.body_region in CENTER_REGIONS or not self.body_side:
            return label
        return f"{label} – {self.get_body_side_display()}"

    @property
    def restriction_is_active(self) -> bool:
        if self.load_restriction in (self.Restriction.NONE, self.Restriction.UNKNOWN):
            return False
        if self.restriction_valid_until and self.restriction_valid_until < timezone.localdate():
            return False
        return True

    @classmethod
    def active_restriction_for(cls, subject):
        """
        Platné omezení zátěže, nebo None.

        Rozhoduje nejnovější vyšetření, které o omezení něco říká („Neuvedeno“
        se přeskočí). Novější „Bez omezení“ tak zruší starší omezení – lékař
        sportovce uvolnil a aplikace nesmí dál tvrdit opak.
        """
        latest = (cls.objects.filter(subject=subject)
                  .exclude(load_restriction=cls.Restriction.UNKNOWN)
                  .order_by("-date", "-pk").first())
        if latest is None or not latest.restriction_is_active:
            return None
        return latest
