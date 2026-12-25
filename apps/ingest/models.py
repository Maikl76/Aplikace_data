"""
Import dat z přístrojů.

Soubor se nejdřív jen přečte (staging). Když je v něm všechno jasné, uloží se hned; jinak čeká,
až člověk odpoví na to, co aplikace neví: Kdo to je? Kdy se měřilo? Sedí hodnoty? (review.py).
Uložený soubor jde vrátit zpět (undo.py).

Adaptér na formát přístroje je jedna malá třída v adapters/, testovatelná
na uložených vzorových souborech.
"""

from django.conf import settings
from django.db import models

from apps.core.models import OrgScopedModel


class ImportBatch(OrgScopedModel):
    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Nahráno"
        PARSED = "parsed", "Čeká na odpověď"
        UNKNOWN = "unknown", "Neznámý přístroj nebo test"
        COMMITTED = "committed", "Uloženo"
        FAILED = "failed", "Chyba"
        CANCELLED = "cancelled", "Zahozeno"

    # Na co ještě někdo musí odpovědět (seznam Čeká na vás).
    WAITING = (Status.PARSED, Status.UNKNOWN)

    raw_file = models.ForeignKey("measurements.RawFile", verbose_name="zdrojový soubor",
                                 on_delete=models.PROTECT, related_name="import_batches")
    adapter = models.CharField("adaptér", max_length=64)
    protocol = models.ForeignKey("catalog.Protocol", verbose_name="výchozí protokol",
                                 on_delete=models.PROTECT, related_name="import_batches",
                                 null=True, blank=True,
                                 help_text="Použije se u řádků, které protokol neurčují samy.")
    status = models.CharField("stav", max_length=12, choices=Status.choices,
                              default=Status.UPLOADED)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="nahrál",
                                    on_delete=models.PROTECT, related_name="import_batches")
    summary = models.JSONField("souhrn kontroly", default=dict, blank=True)
    error = models.TextField("chyba", blank=True)
    committed_at = models.DateTimeField("uloženo", null=True, blank=True)
    # Co uložení založilo a změnilo (jen čísla záznamů) – podle toho jde vrátit zpět (undo.py).
    journal = models.JSONField("co import založil", default=dict, blank=True, editable=False)

    class Meta:
        verbose_name = "import"
        verbose_name_plural = "importy"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.raw_file.original_name} ({self.get_status_display()})"

    @property
    def adapter_label(self) -> str:
        """Přístroj lidsky: „VALD ForceDecks“, „InBody 770“; prázdné, když ho aplikace nezná."""
        from apps.catalog.models import DeviceFormat

        from .adapters import registry

        if self.adapter.startswith(DeviceFormat.PREFIX):
            device = DeviceFormat.objects.filter(
                code=self.adapter.removeprefix(DeviceFormat.PREFIX)).first()
            return device.name if device else self.adapter
        adapter = registry.get(self.adapter)
        return adapter.label.split(" (")[0] if adapter else self.adapter

    @property
    def saved_at(self):
        """Kdy se soubor uložil (u starších importů bez záznamu kdy se nahrál)."""
        return self.committed_at or self.created_at

    def purge_staging(self):
        """
        Po uložení se staging maže. Obsahuje ``subject_hint`` – identifikaci
        tak, jak stála ve zdrojovém souboru, tedy u starých Excelů jméno.
        V provozních tabulkách už žádné jméno není, tak ať nezůstává ani tady.
        """
        self.staged.all().delete()


class StagedMeasurement(models.Model):
    """Rozparsovaná hodnota čekající na potvrzení."""

    class Flag(models.TextChoices):
        OK = "ok", "V pořádku"
        UNKNOWN_SUBJECT = "unknown_subject", "Neznámý klient"
        UNKNOWN_METRIC = "unknown_metric", "Neznámá metrika"
        OUT_OF_RANGE = "range", "Mimo věrohodný rozsah"
        DUPLICATE = "duplicate", "Test už je v aplikaci"

    batch = models.ForeignKey(ImportBatch, verbose_name="import", on_delete=models.CASCADE,
                              related_name="staged")
    row_number = models.PositiveIntegerField("řádek zdroje", default=0)
    subject_hint = models.CharField("identifikace ze souboru", max_length=200, blank=True,
                                    help_text="Jen pro náhled. Po uložení se maže.")
    subject_key = models.CharField("klíč klienta", max_length=128, blank=True, db_index=True,
                                   help_text="Hash identifikace ze zdroje – páruje opakované "
                                             "importy téže osoby bez ukládání jména.")
    subject = models.ForeignKey("subjects.Subject", verbose_name="klient",
                                on_delete=models.SET_NULL, null=True, blank=True)
    protocol_code = models.CharField("kód protokolu", max_length=64, blank=True)
    protocol = models.ForeignKey("catalog.Protocol", verbose_name="protokol",
                                 on_delete=models.SET_NULL, null=True, blank=True)
    session_date = models.DateField("datum měření", null=True, blank=True)
    metric_code = models.CharField("kód metriky", max_length=64, blank=True)
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="metrika",
                               on_delete=models.SET_NULL, null=True, blank=True)
    run_key = models.CharField("identifikace testu ve zdroji", max_length=200, blank=True)
    run_started_at = models.DateTimeField("čas testu", null=True, blank=True)
    trial_number = models.PositiveSmallIntegerField("pokus", default=1)
    side = models.CharField("strana", max_length=1, blank=True)
    mode = models.CharField("režim", max_length=3, blank=True)
    speed = models.FloatField("rychlost", null=True, blank=True)
    segment = models.CharField("segment", max_length=32, blank=True)
    value = models.FloatField("hodnota", null=True, blank=True)
    flag = models.CharField("příznak", max_length=20, choices=Flag.choices, default=Flag.OK)
    message = models.CharField("zpráva", max_length=255, blank=True)

    class Meta:
        verbose_name = "hodnota ke kontrole"
        verbose_name_plural = "hodnoty ke kontrole"
        ordering = ["row_number"]

    def __str__(self):
        return f"{self.subject_hint} / {self.metric_code} = {self.value}"


class WatchedFile(models.Model):
    """
    Soubor ze sledované složky a co se s ním stalo. Složka se prochází znovu
    a znovu – podle názvu, velikosti a času změny se pozná, co už bylo.
    Soubory se nikam nepřesouvají, složka patří přístroji.
    """

    class Status(models.TextChoices):
        COMMITTED = "ulozeno", "Uloženo samo"
        WAITING = "ceka", "Čeká na kontrolu"
        SKIPPED = "preskoceno", "Přeskočeno"
        FAILED = "chyba", "Nešlo načíst"

    organization = models.ForeignKey("core.Organization", verbose_name="organizace",
                                     on_delete=models.CASCADE, related_name="watched_files")
    name = models.CharField("soubor", max_length=255)
    size = models.BigIntegerField("velikost", default=0)
    modified_at = models.DateTimeField("změněn")
    content_hash = models.CharField("otisk obsahu", max_length=64, blank=True)
    status = models.CharField("stav", max_length=12, choices=Status.choices)
    batch = models.ForeignKey(ImportBatch, verbose_name="import", on_delete=models.SET_NULL,
                              null=True, blank=True, related_name="watched_files")
    message = models.CharField("zpráva", max_length=255, blank=True)
    created_at = models.DateTimeField("zpracováno", auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "soubor ze sledované složky"
        verbose_name_plural = "soubory ze sledované složky"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.get_status_display()})"
