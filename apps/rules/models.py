"""
Pravidla jako data, ne jako kód.

Třívrstvý model doporučení:
  1. Pravidlo (deterministické)  -> vzniká nález a VŠECHNA čísla
  2. Evidence (apps.evidence)    -> k nálezu se připojí citace
  3. Jazykový model              -> text, který nesmí počítat ani citovat nic navíc

Díky tomu je každé tvrzení ve zprávě dohledatelné a obhajitelné.
"""

from django.conf import settings
from django.db import models

from apps.catalog.models import CatalogModel, ReviewedMixin, ReviewStatus
from apps.core.models import TimeStampedModel

# Stav pravidla (to pravidlo) – v databázi stejné kódy jako u norem a MDC.
STATUS_LABELS = {
    ReviewStatus.PROPOSED: "návrh – vypnuté",
    ReviewStatus.ACTIVE: "platné",
    ReviewStatus.REPLACED: "nahrazené",
    ReviewStatus.RETIRED: "vyřazené – vypnuté",
    ReviewStatus.REJECTED: "odmítnuté",
}
# Změna těchto polí mění nálezy ve zprávách – vzniká nová verze (nový záznam).
SUBSTANTIVE_FIELDS = ("condition", "contraindication", "severity", "finding_template",
                      "recommendation_template", "applies_to_sport", "window_days")


class Severity(models.TextChoices):
    INFO = "info", "Informativní"
    LOW = "low", "Nízká"
    MEDIUM = "medium", "Střední"
    HIGH = "high", "Vysoká"


class Rule(ReviewedMixin, CatalogModel):
    """
    Podmínka se vyhodnocuje nad metrikami měření. Formát podmínky je
    záměrně omezený (ne volný Python) – pravidlo musí být čitelné,
    auditovatelné a musí ho umět zkontrolovat i nekodér.

    Verze a stavy jako u MDC a norem (apps.rules.versions): každá verze je
    vlastní záznam se stejným kódem. Změna podmínky, textů, závažnosti,
    kontraindikace nebo sportu založí novou verzi a dosavadní zůstane jako
    „nahrazené“ – i s nálezy, které vytvořila, a s tím, kdo, kdy a proč ji
    změnil. Nálezy dává jen „platné“ pravidlo; „návrh“ a „vyřazené“ jsou vypnuté.

    Příklad condition (strana, režim, rychlost a segment patří do "where"):
        {"metric": "ir_er_ratio", "op": "<", "value": 1.0, "where": {"speed": 210}}

    Příklad contraindication (bezpečnostní pojistka – pravidlo se potlačí,
    když má sportovec platné omezení zátěže od lékaře):
        {"load_restriction": true}

    Tvar se kontroluje při ukládání (``clean``), aby špatně zapsané
    pravidlo neprošlo a nesedělo na víc měření, než má.
    """

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=200)
    version = models.PositiveSmallIntegerField("verze", default=1)
    applies_to_sport = models.ForeignKey("subjects.Sport",
                                         verbose_name="platí pro sport nebo zaměření",
                                         on_delete=models.CASCADE, null=True, blank=True,
                                         help_text="Prázdné = pro všechny sporty i zaměření.")
    condition = models.JSONField(
        "podmínka", default=dict,
        help_text='Např. {"metric": "ir_er_ratio", "op": "<", "value": 1.0, '
                  '"where": {"speed": 210}}. Druhy: metric, asymmetry, change, z; '
                  "skládání: all, any.")
    contraindication = models.JSONField(
        "kontraindikace", default=dict, blank=True,
        help_text='Podmínka, která pravidlo potlačí: {"load_restriction": true} = platné '
                  "omezení zátěže od lékaře.")
    severity = models.CharField("závažnost", max_length=10, choices=Severity.choices,
                                default=Severity.MEDIUM)
    finding_template = models.TextField("text nálezu",
                                        help_text="Šablona, např. 'Poměr IR/ER {value:.2f} "
                                                  "je pod doporučenou hodnotou {threshold:.2f}.'")
    recommendation_template = models.TextField("text doporučení", blank=True)
    # Zdroj hranice, když není z článku: zkušenost laboratoře jednou větou (do zprávy nejde,
    # zpráva cituje jen články; v přehledu pravidel je u pravidla jako zdroj).
    experience = models.CharField(
        "vlastní zkušenost", max_length=500, blank=True,
        help_text="Odkud hranice je, když ne z článku – jednou větou (např. „Z 40 měření "
                  "juniorů v naší laboratoři: pod touto hodnotou častěji zranění.“).")
    # Souvislosti mezi metodikami (apps.rules.souvislosti): hodnoty z více dnů a genotyp.
    window_days = models.PositiveSmallIntegerField(
        "časové okno (dny)", default=0,
        help_text="0 = jen hodnoty testovacího dne. Číslo = poslední hodnota každého ukazatele "
                  "za tolik dní do testovacího dne – spiroergometrie v pondělí a síla ve středu "
                  "se potkají v jednom pravidle; ve zprávě je u hodnoty test a datum.")
    genetics_approvals = models.JSONField(
        "schválení garanty genetiky", default=list, blank=True,
        help_text="U pravidla s genotypem: kteří garanti dotčených genetických oblastí tuto "
                  "verzi schválili [{oblast, nazev_oblasti, kdo, jmeno, kdy}]. Bez schválení "
                  "všech dotčených oblastí pravidlo nálezy nedává.")

    # stav, verze a rozhodnutí (jako u MDC)
    Status = ReviewStatus
    status = models.CharField(
        "stav", max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.ACTIVE,
        db_index=True, help_text="Nálezy dává jen platné pravidlo. Nahrazené = starší verze "
                                 "(zůstává kvůli vydaným zprávám); návrh a vyřazené = vypnuté.")
    reason = models.TextField("proč tato verze", blank=True,
                              help_text="Proč pravidlo vzniklo, nebo proč se změnilo.")
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="verzi založil účet",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    proposed_by_name = models.CharField("verzi založil (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodnutí – účet",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodnutí – jméno", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)
    decision_reason = models.TextField("proč zapnuto / vyřazeno", blank=True)
    replaced_by = models.ForeignKey("self", verbose_name="nahrazeno verzí",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    ai = models.JSONField("návrh AI", null=True, blank=True,
                          help_text="Podklady návrhu z článku (apps.rules.ai): model, citovaná "
                                    "věta, populace, varování, zkouška na datech.")

    class Meta:
        verbose_name = "pravidlo"
        verbose_name_plural = "pravidla"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code", "version"],
                                    name="uniq_rule_code_version"),
        ]

    def __str__(self):
        return f"{self.name} (v{self.version})"

    @property
    def is_active(self) -> bool:
        """Dává nálezy do zpráv (platné pravidlo)."""
        return self.status == ReviewStatus.ACTIVE

    @property
    def is_current(self) -> bool:
        """Aktuální verze (ne nahrazená starší)."""
        return self.status != ReviewStatus.REPLACED

    @property
    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)

    def clean(self):
        """Špatně zapsané pravidlo se neuloží – chyba se ukáže u pole s nápovědou."""
        from django.core.exceptions import ValidationError

        from apps.catalog.models import MetricDef

        from .engine import (
            RuleError,
            template_fields,
            validate_condition,
            validate_contraindication,
            validate_template,
        )

        errors = {}
        try:
            validate_condition(self.condition,
                               metrics=set(MetricDef.objects.values_list("code", flat=True)))
        except RuleError as exc:
            errors["condition"] = str(exc)
        try:
            validate_contraindication(self.contraindication)
        except RuleError as exc:
            errors["contraindication"] = str(exc)
        if "condition" not in errors:
            fields = template_fields(self.condition)
            for name in ("finding_template", "recommendation_template"):
                try:
                    validate_template(getattr(self, name), fields)
                except RuleError as exc:
                    errors[name] = str(exc)
        if errors:
            raise ValidationError(errors)


class RuleArticle(models.Model):
    """Evidence visí na pravidle, ne na volném textu."""

    rule = models.ForeignKey(Rule, verbose_name="pravidlo", on_delete=models.CASCADE,
                             related_name="rule_articles")
    article = models.ForeignKey("evidence.Article", verbose_name="článek",
                                on_delete=models.PROTECT, related_name="rule_articles")
    relevance_note = models.CharField("proč je relevantní", max_length=500, blank=True)

    class Meta:
        verbose_name = "evidence pravidla"
        verbose_name_plural = "evidence pravidel"
        constraints = [
            models.UniqueConstraint(fields=["rule", "article"], name="uniq_rule_article"),
        ]

    def __str__(self):
        return f"{self.rule.code} <- {self.article}"


class Finding(TimeStampedModel):
    """Konkrétní nález pro konkrétní měření. Tady vznikají čísla do zprávy."""

    session = models.ForeignKey("measurements.TestSession", verbose_name="testovací den",
                                on_delete=models.CASCADE, related_name="findings")
    rule = models.ForeignKey(Rule, verbose_name="pravidlo", on_delete=models.PROTECT,
                             related_name="findings")
    rule_version = models.PositiveSmallIntegerField("verze pravidla")
    severity = models.CharField("závažnost", max_length=10, choices=Severity.choices)
    values = models.JSONField("hodnoty", default=dict,
                              help_text="Čísla, která pravidlo použilo. Text zprávy "
                                        "nesmí obsahovat žádná jiná.")
    text = models.TextField("text nálezu")
    suppressed = models.BooleanField("potlačeno kontraindikací", default=False)
    suppressed_reason = models.CharField("důvod potlačení", max_length=255, blank=True)

    class Meta:
        verbose_name = "nález"
        verbose_name_plural = "nálezy"
        ordering = ["-severity", "rule__code"]

    def __str__(self):
        return f"{self.session.subject.code}: {self.rule.code}"


class RuleSuggestionRun(TimeStampedModel):
    """
    Běh návrhů pravidel pomocí AI (apps.rules.ai): z jednoho článku, nebo pro
    ukazatel či sport z více zařazených článků. Provozní záznam – co se prošlo,
    kolik návrhů vzniklo a které se zahodily a proč. S katalogem se nepřenáší.
    """

    class Status(models.TextChoices):
        RUNNING = "bezi", "běží"
        DONE = "hotovo", "hotovo"
        FAILED = "chyba", "chyba"

    organization = models.ForeignKey("core.Organization", verbose_name="pracoviště",
                                     on_delete=models.CASCADE, related_name="+")
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="spustil účet",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    article = models.ForeignKey("evidence.Article", verbose_name="článek",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="ukazatel",
                               on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    model = models.CharField("model", max_length=200, blank=True)
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.RUNNING, db_index=True)
    articles = models.PositiveSmallIntegerField("prošlých článků", default=0)
    proposed = models.PositiveSmallIntegerField("návrhů", default=0)
    discarded = models.JSONField("zahozené návrhy", default=list, blank=True,
                                 help_text="[{\"clanek\", \"nazev\", \"duvod\"}] – co neprošlo kontrolou.")
    notes = models.JSONField("poznámky", default=list, blank=True,
                             help_text="Po článcích: bez prahu, už odmítnuto, chyba modelu…")
    error = models.TextField("chyba", blank=True)
    finished_at = models.DateTimeField("dokončeno", null=True, blank=True)

    class Meta:
        verbose_name = "běh návrhů pravidel"
        verbose_name_plural = "běhy návrhů pravidel"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Návrhy pravidel {self.created_at:%d.%m.%Y %H:%M} – {self.target_label}"

    @property
    def result_text(self) -> str:
        """„1 návrh · prošlé články: 3 · zahozené kontrolou: 2“."""
        n = self.proposed
        text = f"{n} {'návrh' if n == 1 else 'návrhy' if 2 <= n <= 4 else 'návrhů'}"
        text += f" · prošlé články: {self.articles}"
        if self.discarded:
            text += f" · zahozené kontrolou: {len(self.discarded)}"
        return text

    @property
    def target_label(self) -> str:
        if self.article_id:
            return f"z článku {self.article}"
        parts = [self.metric.name if self.metric_id else "",
                 self.sport.name if self.sport_id else ""]
        return "pro " + " · ".join(p for p in parts if p) if any(parts) else "pro celý katalog"
