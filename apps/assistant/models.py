"""
Asistentka: anonymní záznam dotazů.

Otázka se ukládá **bez účtu** (rozhodnutí 12/2026) – správce z nich vidí, na co se
lidé ptají a kde asistentka nevěděla, a podle toho doplní nápovědu. Prohlížeč tazatele
si odpověď vyzvedne podle náhodného klíče (``token``); nikdo jiný ho nezná.
"""

import uuid

from django.db import models

from apps.core.models import Organization, TimeStampedModel


class AssistantQuestion(TimeStampedModel):
    class Status(models.TextChoices):
        WRITING = "pise", "Model píše odpověď"
        ANSWERED = "odpoved", "Odpověď od modelu"
        PASSAGES = "pasaze", "Jen pasáže nápovědy"
        NOTHING = "nenasla", "Nic nenašla"
        FAILED = "chyba", "Model odpověď nedal"

    organization = models.ForeignKey(Organization, verbose_name="pracoviště",
                                     on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="assistant_questions")
    token = models.UUIDField("klíč pro vyzvednutí odpovědi", default=uuid.uuid4, unique=True,
                             editable=False)
    page = models.CharField("stránka, odkud dotaz přišel", max_length=200, blank=True)
    question = models.TextField("otázka")
    status = models.CharField("výsledek", max_length=8, choices=Status.choices,
                              default=Status.NOTHING, db_index=True)
    answer = models.TextField("odpověď", blank=True)
    sources = models.JSONField("pasáže nápovědy", default=list, blank=True,
                               help_text="[{klic, dokument, nadpis}] – z čeho odpověď vyšla.")
    targets = models.JSONField("nabídnuté stránky", default=list, blank=True)
    model = models.CharField("model", max_length=120, blank=True)
    seconds = models.FloatField("doba odpovědi (s)", null=True, blank=True)
    note = models.CharField("poznámka", max_length=300, blank=True,
                            help_text="Proč odpověď není od modelu (model neběží, chyba…).")
    helpful = models.BooleanField("pomohlo", null=True, blank=True)

    class Meta:
        verbose_name = "dotaz asistentce"
        verbose_name_plural = "dotazy asistentce"
        ordering = ["-created_at"]

    def __str__(self):
        return self.question[:60]

    @property
    def is_writing(self) -> bool:
        return self.status == self.Status.WRITING
