"""
Genetika ve sportu.

Obsah (genové karty) je data s verzí a stavem, ne kód: do zprávy smí jen
schválená verze karty a schválenou verzi nikdo nepřepíše – změna je nová
verze. Původní znění z podkladů zůstává jako verze 1 „jen ke čtení“, aby
bylo kdykoli dohledatelné, co se při revizi změnilo a proč.

Za každou oblast (výkon a trénink, pohybový aparát, regenerace…) odpovídá
garant – metodik, který její karty schvaluje. Genotypy sportovců leží
šifrovaně vlastním klíčem, vždy za platným souhlasem „Genetická data“;
odvolání souhlasu je smaže. Trenér genetiku nevidí nikdy.
"""

from django.conf import settings
from django.db import models

from apps.catalog.models import CatalogModel
from apps.core.models import TimeStampedModel

from . import crypto

# Odůvodnění rozhodnutí v revizi, které vzniklo z návrhu AI (souhrn karty to ukáže štítkem):
# „Návrh AI (model) přijat: …“ = návrh přijatý jedním klikem (review_ai.accept),
# „Podle návrhu AI (model): …“ = člověk převzal zdůvodnění nebo upravil návrh a uložil sám.
AI_ACCEPTED = "Návrh AI ("
AI_ADOPTED = "Podle návrhu AI"
# Revize krok za krokem: záznam o změně textu karty a záznam o vrácení rozhodnutí.
REVIEW_REASON = "Vyřešeno v revizi krok za krokem"
UNDO_PREFIX = "Vráceno: "
# Záznam o změně textu odpovědí na některou ze čtyř otázek u genu (gene_setup.py).
ANSWER_REASON = "Odpověď na otázku"
# Starší zápisy z revize krok za krokem mají v důvodu jen problémy úkolu (review.tasks_for).
LEGACY_REVIEW_REASONS = ("značka k ověření [", "nepřípustný výrok „", "text chybí")
# Zdroj z PubMedu, který do karty přidal přijatý (nebo upravený) návrh AI.
AI_SOURCE_TITLE = "Nový zdroj z PubMedu (návrh AI) – k ověření"


def person_label(user) -> str:
    """Jméno účtu k zobrazení (celé jméno, jinak přihlašovací)."""
    if user is None:
        return ""
    return user.get_full_name() or user.get_username()


class Domain(CatalogModel):
    """Oblast, za kterou odpovídá konkrétní metodik (garant)."""

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=120)
    description = models.TextField("popis", blank=True)
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    guarantors = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name="garanti", blank=True,
        related_name="guaranteed_domains",
        help_text="Metodici, kteří za oblast odpovídají. Jen garant oblasti smí schválit "
                  "její genovou kartu; karty své oblasti smí i upravovat.")
    card_editors = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name="metodici pro genové karty", blank=True,
        related_name="card_domains",
        help_text="Metodici, které správce určil k přípravě a úpravám genových karet oblasti "
                  "(Kolegové → Přístup). Schvaluje dál jen garant.")
    # Fenotyp oblasti: co se v ní měří. Zpráva to ukáže PŘED genotypem –
    # měření mluví první, genotyp je kontext.
    metrics = models.ManyToManyField(
        "catalog.MetricDef", verbose_name="ukazatele oblasti", blank=True,
        related_name="gene_domains",
        help_text="Co se v oblasti měří. Genetická zpráva u oblasti ukáže poslední hodnotu, "
                  "normu slovy a změnu proti minulému měření – před genotypem.")
    show_measurements = models.BooleanField(
        "hodnoty měření ve zprávě", default=True,
        help_text="Zapnuto: zpráva u oblasti uvede hodnoty měření (test, datum, kvalita, norma "
                  "jen s referenčním souborem). Vypnuto (první verze podle podkladů): jen "
                  "které výsledky jsou k dispozici, bez hodnot a bez vyhodnocení.")
    uses_fatigue = models.BooleanField(
        "sledovat únavu a RPE", default=False,
        help_text="Zpráva v oblasti ukáže subjektivní únavu z testovacích dnů a RPE po testech.")
    is_active = models.BooleanField("aktivní", default=True)
    metrics_seeded = models.BooleanField(
        "výchozí ukazatele doplněny", default=False, editable=False,
        help_text="Výchozí ukazatele se oblasti doplní jen jednou; pak je volí správce (i žádné).")

    class Meta:
        verbose_name = "oblast"
        verbose_name_plural = "oblasti"
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uniq_domain_code"),
        ]

    def __str__(self):
        return self.name

    def is_guarantor(self, user) -> bool:
        if user is None or not user.is_authenticated:
            return False
        return bool(user.is_superuser) or self.guarantors.filter(pk=user.pk).exists()


class GeneVariant(CatalogModel):
    """
    Jedna varianta panelu (gen + rsID). Drží kanonický zápis genotypů;
    jak genotyp píše laboratoř, říká položka panelu.
    """

    gene = models.CharField("gen", max_length=32, help_text="Např. ACTN3 nebo MCM6/LCT.")
    full_name = models.CharField("plný název genu", max_length=200, blank=True)
    rsid = models.CharField("rsID", max_length=32, help_text="Např. rs1815739.")
    notation = models.CharField("zápis varianty", max_length=200, blank=True,
                                help_text="Např. rs1815739 (c.1729C>T; p.Arg577Ter; R577X).")
    domain = models.ForeignKey(Domain, verbose_name="oblast", on_delete=models.PROTECT,
                               related_name="variants")
    subtitle = models.CharField(
        "téma pro klienta", max_length=200, blank=True,
        help_text="Jak se gen jmenuje v seznamu genů a ve zprávě, např. „Síla a výbušnost“.")
    genotypes = models.JSONField(
        "genotypy", default=list,
        help_text='Kanonický zápis, např. ["CC", "CT", "TT"] nebo ["II", "ID", "DD"].')
    genotype_aliases = models.JSONField(
        "jiné zápisy genotypů", default=dict, blank=True,
        help_text='Např. {"CC": "RR", "CT": "RX", "TT": "XX"}.')
    strand_note = models.TextField(
        "poznámka k zápisu", blank=True,
        help_text="Strandová nejednoznačnost, vztah k jinému rsID, konvence A/G vs. C/T…")
    opposite_strand = models.BooleanField(
        "písmena podle opačného vlákna", default=False,
        help_text="Písmena genotypů na kartě jsou podle genu, který leží na opačném vlákně DNA "
                  "– tedy opačně, než je uvádí databáze dbSNP. Rozhoduje u genů s písmeny A/T "
                  "nebo C/G, kde se to z výsledku laboratoře nepozná.")
    frequency_source = models.CharField("zdroj frekvencí", max_length=500, blank=True)
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    is_active = models.BooleanField(
        "aktivní", default=True,
        help_text="Vypnutá varianta se nikde nezobrazuje a do zpráv nejde; uložené genotypy "
                  "zůstávají. Vyřazení z panelu se dělá u panelu.")

    class Meta:
        verbose_name = "genová varianta"
        verbose_name_plural = "genové varianty"
        ordering = ["order", "gene"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "rsid"], name="uniq_variant_rsid"),
        ]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        return f"{self.gene} / {self.rsid}"

    @property
    def topic(self) -> str:
        """Téma genu srozumitelně („Kofein“); bez něj gen sám."""
        return self.subtitle.strip() or self.gene

    def alias(self, genotype: str) -> str:
        return str(self.genotype_aliases.get(genotype, "") or "")

    def genotype_label(self, genotype: str) -> str:
        alias = self.alias(genotype)
        return f"{genotype} ({alias})" if alias else genotype

    def canonical(self, raw: str) -> str | None:
        """
        Kanonický genotyp ze zápisu („C/T“, „TC“, „RX“ → „CT“), nebo None,
        když zápis neodpovídá žádnému známému genotypu. Nikdy nehádá.
        """
        text = (raw or "").strip().upper().replace("/", "").replace(" ", "").replace("-", "")
        if not text:
            return None
        codes = {str(g).upper(): str(g) for g in self.genotypes}
        aliases = {str(v).upper(): k for k, v in self.genotype_aliases.items() if v}
        for candidate in (text, text[::-1] if len(text) == 2 else ""):
            if candidate in codes:
                return codes[candidate]
            if candidate in aliases:
                return aliases[candidate]
        return None

    def current_card(self):
        """Schválená verze karty, nebo None – jen ta smí do zprávy."""
        return self.cards.filter(status=GeneCard.Status.APPROVED).order_by("-version").first()

    def latest_card(self):
        return self.cards.order_by("-version").first()


class GenePanel(CatalogModel):
    """Sada variant, kterou laboratoř vyšetřuje, včetně zápisu genotypů laboratoře."""

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=200)
    version = models.PositiveSmallIntegerField("verze", default=1)
    provider = models.CharField("laboratoř", max_length=200, blank=True,
                                help_text="Kdo genotypizaci provádí.")
    note = models.TextField("poznámka", blank=True)
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "panel variant"
        verbose_name_plural = "panely variant"
        ordering = ["name", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code", "version"],
                                    name="uniq_panel_code_version"),
        ]

    def __str__(self):
        return f"{self.name} (v{self.version})"

    def active_items(self):
        return (self.items.filter(variant__is_active=True)
                .select_related("variant", "variant__domain").order_by("order", "pk"))


class PanelItem(models.Model):
    panel = models.ForeignKey(GenePanel, verbose_name="panel", on_delete=models.CASCADE,
                              related_name="items")
    variant = models.ForeignKey(GeneVariant, verbose_name="varianta", on_delete=models.PROTECT,
                                related_name="panel_items")
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    lab_label = models.CharField("označení u laboratoře", max_length=120, blank=True,
                                 help_text="Jak variantu píše laboratoř ve výsledku.")
    genotype_map = models.JSONField(
        "převod zápisu laboratoře", default=dict, blank=True,
        help_text='Zápis laboratoře → kanonický genotyp, např. {"RR": "CC", "RX": "CT"}. '
                  "Prázdné = laboratoř píše kanonicky (nebo některý z jiných zápisů varianty).")
    note = models.CharField("poznámka", max_length=255, blank=True)
    # Zápis laboratoře potvrzený podle vzorového výsledku (apps/genetics/notation.py). Bez něj
    # nejde výsledek opsat: u genů s písmeny A/T a C/G se opačný zápis z písmen nepozná.
    confirmed_at = models.DateTimeField("zápis potvrzen", null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="zápis potvrdil",
                                     on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    confirmed_by_name = models.CharField("zápis potvrdil (jméno)", max_length=150, blank=True)

    class Meta:
        verbose_name = "varianta v panelu"
        verbose_name_plural = "varianty v panelu"
        ordering = ["order", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["panel", "variant"], name="uniq_panel_variant"),
        ]

    def __str__(self):
        return f"{self.panel} – {self.variant}"

    def normalize(self, raw: str) -> str | None:
        text = (raw or "").strip()
        if not text:
            return None
        mapping = {str(k).strip().upper(): v for k, v in (self.genotype_map or {}).items()}
        plain = text.upper().replace("/", "").replace(" ", "")
        for candidate in (plain, text.upper(), plain[::-1] if len(plain) == 2 else ""):
            if candidate in mapping:
                return self.variant.canonical(mapping[candidate])
        return self.variant.canonical(text)


class GeneCard(CatalogModel):
    """
    Verze genové karty. Původní znění (v1) je jen ke čtení; revize se dělá
    v nové verzi; schválit ji smí jen garant oblasti; schválená verze je
    neměnná – další změna je zase nová verze.
    """

    class Status(models.TextChoices):
        ORIGINAL = "original", "Původní znění (jen ke čtení)"
        DRAFT = "draft", "Návrh"
        REVIEW = "review", "V revizi (čeká na garanta)"
        APPROVED = "approved", "Schváleno"
        SUPERSEDED = "superseded", "Nahrazeno novější verzí"
        RETIRED = "retired", "Vyřazeno"

    EDITABLE = (Status.DRAFT, Status.REVIEW)

    variant = models.ForeignKey(GeneVariant, verbose_name="varianta", on_delete=models.CASCADE,
                                related_name="cards")
    version = models.PositiveSmallIntegerField("verze", default=1)
    status = models.CharField("stav", max_length=12, choices=Status.choices,
                              default=Status.DRAFT)
    supersedes = models.ForeignKey("self", verbose_name="nahrazuje", on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="superseded_by")
    review_priorities = models.TextField("revizní priority", blank=True)
    biology_expert = models.TextField("biologická funkce – odborně", blank=True)
    biology_client = models.TextField("biologická funkce – pro klienta", blank=True)
    effect = models.TextField("účinek varianty", blank=True)
    limitations = models.TextField("omezení interpretace", blank=True)
    frequency_note = models.TextField("poznámka k frekvencím", blank=True)
    related_areas = models.JSONField("související oblasti", default=list, blank=True,
                                     help_text="Volný seznam, např. [\"Aerobní kapacita\"].")
    import_note = models.TextField("poznámka z podkladů", blank=True,
                                   help_text="Co o kartě říkaly podklady při převodu; jen ke čtení.")
    change_summary = models.TextField("přehled změn proti předchozí verzi", blank=True)
    # Kdo a kdy odpověděl na čtyři otázky u genu a co navrhli ostatní (apps/genetics/answers.py).
    # None u schválené karty = schválená celá (starší postup), všechny čtyři odpovědi platí.
    answers = models.JSONField("odpovědi na čtyři otázky", null=True, blank=True, default=None,
                               editable=False)
    interactions_loaded = models.BooleanField(
        "interakce z podkladů načtené", default=False, editable=False,
        help_text="Kombinace z podkladů karty už jednou načtené – smazanou se při aktualizaci "
                  "znovu nezaloží.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="založil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="schválil",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="approved_gene_cards")
    approved_at = models.DateTimeField("schváleno", null=True, blank=True)
    approved_by_name = models.CharField(
        "schválil (jméno)", max_length=150, blank=True,
        help_text="Kdo kartu schválil v jiné instanci, když tu jeho účet není (přenos nastavení).")

    class Meta:
        verbose_name = "genová karta"
        verbose_name_plural = "genové karty"
        ordering = ["variant__order", "variant__gene", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["variant", "version"], name="uniq_card_version"),
        ]

    def __str__(self):
        return f"{self.variant.label} v{self.version}"

    @property
    def label(self) -> str:
        return str(self)

    @property
    def is_editable(self) -> bool:
        return self.status in self.EDITABLE

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    @property
    def approver_label(self) -> str:
        """Kdo kartu schválil: účet, jinak jméno přenesené z jiné instance."""
        return person_label(self.approved_by) or self.approved_by_name

    def text_for(self, genotype: str):
        return self.genotype_texts.filter(genotype=genotype).first()


class GenotypeText(models.Model):
    """Co karta říká o jednom genotypu – klientovi a odborníkovi."""

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="genotype_texts")
    genotype = models.CharField("genotyp", max_length=16)
    client_text = models.TextField("interpretace pro klienta", blank=True)
    expert_text = models.TextField("interpretace pro odborníka", blank=True)
    frequency = models.CharField("frekvence", max_length=200, blank=True,
                                 help_text="S populací a zdrojem, např. „32 % (Evropané, gnomAD v4)“.")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "text pro genotyp"
        verbose_name_plural = "texty pro genotypy"
        ordering = ["order", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["card", "genotype"], name="uniq_card_genotype_text"),
        ]

    def __str__(self):
        return f"{self.card} – {self.genotype}"


class Recommendation(models.Model):
    """Doporučení s důvodem. Bez důvodu se karta neschválí."""

    class Kind(models.TextChoices):
        SPORT = "sport", "Sportovní doporučení"
        TRAINING = "training", "Tréninková doporučení"
        NUTRITION = "nutrition", "Výživa"
        REGENERATION = "regeneration", "Regenerace"
        RISK = "risk", "Rizika"
        OTHER = "other", "Jiné"

    class Basis(models.TextChoices):
        VARIANT = "variant", "Doložená interpretace varianty"
        QUESTIONNAIRE = "questionnaire", "Odpověď v dotazníku"
        GENERAL = "general", "Obecný postup (platí bez ohledu na genotyp)"
        MEASUREMENT = "measurement", "Budoucí měření"

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="recommendations")
    genotype = models.CharField("genotyp", max_length=16, blank=True,
                                help_text="Prázdné = platí pro všechny genotypy.")
    kind = models.CharField("druh", max_length=12, choices=Kind.choices, default=Kind.OTHER)
    text = models.TextField("text")
    basis = models.CharField("důvod doporučení", max_length=14, choices=Basis.choices, blank=True,
                             help_text="Co doporučení odůvodňuje. Bez důvodu kartu nejde schválit.")
    merge_key = models.SlugField("klíč pro slučování", max_length=64, blank=True,
                                 help_text="Stejný klíč napříč kartami = ve zprávě se doporučení "
                                           "sloučí (důvody zůstanou).")
    protocol = models.ForeignKey("catalog.Protocol", verbose_name="test k posouzení",
                                 on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="gene_recommendations",
                                 help_text="U důvodu „budoucí měření“: kterým testem se znak "
                                           "posoudí. Zpráva pak řekne, zda už výsledek je.")
    goals = models.JSONField(
        "pro cíl klienta", default=list, blank=True,
        help_text="U budoucího měření: kódy cílů z dotazníku (otázka „cil“), pro které má "
                  "měření smysl. Prázdné = zpráva měření nabídne bez ohledu na cíl.")
    is_active = models.BooleanField(
        "použít ve zprávě", default=True,
        help_text="Vypnuté doporučení zůstane v kartě, ale do zprávy nejde.")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "doporučení"
        verbose_name_plural = "doporučení"
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.genotype or 'všechny'})"


class CardEvidence(models.Model):
    """Řádek důkazů (E01…): znak, podklad a omezení, co z něj smí do reportu."""

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="evidence")
    code = models.CharField("označení", max_length=12, blank=True, help_text="Např. E01.")
    trait = models.CharField("znak", max_length=200)
    basis_text = models.TextField("podklad a omezení")
    usage = models.TextField("použití v reportu", blank=True)
    source_labels = models.CharField("zdroje", max_length=120, blank=True,
                                     help_text="Označení zdrojů karty, např. „S1, S2“.")
    article = models.ForeignKey("evidence.Article", verbose_name="článek v knihovně",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="gene_evidence")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "důkaz"
        verbose_name_plural = "důkazy"
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.code} {self.trait}".strip()


class CardSource(models.Model):
    """Zdroj (literatura) karty; může být napojený na článek v knihovně."""

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="sources")
    label = models.CharField("označení", max_length=12, blank=True, help_text="Např. S1.")
    title = models.CharField("k čemu", max_length=200, blank=True)
    citation = models.TextField("citace")
    url = models.CharField("odkaz", max_length=500, blank=True)
    article = models.ForeignKey("evidence.Article", verbose_name="článek v knihovně",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="gene_sources")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "zdroj karty"
        verbose_name_plural = "zdroje karty"
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.label} {self.citation[:60]}".strip()


class ForbiddenStatement(models.Model):
    """Výrok, který se ve zprávě nesmí objevit. Bez karty = platí pro všechny."""

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             null=True, blank=True, related_name="forbidden_statements",
                             help_text="Prázdné = platí pro všechny karty.")
    text = models.CharField("výrok", max_length=300)
    note = models.CharField("proč", max_length=255, blank=True)

    class Meta:
        verbose_name = "nepřípustný výrok"
        verbose_name_plural = "nepřípustné výroky"
        ordering = ["pk"]

    def __str__(self):
        return self.text


class ContextScenario(models.Model):
    """
    Kontext: co karta říká, když klient v dotazníku odpoví určitým způsobem
    (nebo když něco ukáže měření). Scénáře s měřením jsou ve V1 vypnuté –
    měření genotyp nikdy „nepotvrzuje“.
    """

    class Kind(models.TextChoices):
        QUESTIONNAIRE = "questionnaire", "Odpověď v dotazníku"
        MEASUREMENT = "measurement", "Měření"
        OTHER = "other", "Jiný"

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="scenarios")
    kind = models.CharField("zdroj", max_length=14, choices=Kind.choices, default=Kind.OTHER)
    title = models.CharField("název", max_length=200, blank=True)
    statement = models.TextField("odpověď / výsledek",
                                 help_text="Např. „Lépe zvládám delší souvislou zátěž…“")
    question = models.ForeignKey("catalog.Question", verbose_name="otázka dotazníku",
                                 on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="gene_scenarios",
                                 help_text="Která odpověď scénář spouští, říká „shoda odpovědi“.")
    answer_match = models.JSONField(
        "shoda odpovědi", default=dict, blank=True,
        help_text='Např. {"choices": ["vytrvalost"]} (zvolená možnost), {"value": 1} (ano/ne), '
                  '{"min": 7} nebo {"max": 3} (škála, číslo).')
    condition = models.JSONField("podmínka nad měřením", default=dict, blank=True,
                                 help_text='Stejný zápis jako u pravidel, např. '
                                           '{"z": "wingate_pmax_th", "op": ">", "value": 1}.')
    is_active = models.BooleanField("aktivní", default=False,
                                    help_text="Jen aktivní scénář se použije ve zprávě.")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "kontextový scénář"
        verbose_name_plural = "kontextové scénáře"
        ordering = ["order", "pk"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.statement[:60]}"

    def clean(self):
        """Špatně zapsaný scénář se neuloží – podmínka i shoda odpovědi se kontrolují."""
        from django.core.exceptions import ValidationError

        errors = {}
        if self.kind == self.Kind.MEASUREMENT and self.condition:
            from apps.catalog.models import MetricDef
            from apps.rules.engine import RuleError, validate_condition

            try:
                validate_condition(self.condition, genotype=False,
                                   metrics=set(MetricDef.objects.values_list("code", flat=True)))
            except RuleError as exc:
                errors["condition"] = str(exc)
        if self.answer_match and not set(self.answer_match) & {"choices", "value", "min", "max"}:
            errors["answer_match"] = 'Použijte "choices", "value", "min" nebo "max".'
        if self.is_active and self.kind == self.Kind.QUESTIONNAIRE and not (
                self.question_id and self.answer_match):
            errors["is_active"] = "Aktivní scénář z dotazníku potřebuje otázku a shodu odpovědi."
        if self.is_active and self.kind == self.Kind.MEASUREMENT and not self.condition:
            errors["is_active"] = "Aktivní scénář s měřením potřebuje podmínku nad měřením."
        if errors:
            raise ValidationError(errors)

    def matches(self, answer) -> bool:
        """Spouští scénář tahle odpověď? Jen odpovězená otázka; „nevím“ nikdy."""
        if answer is None or not answer.is_answered or not self.answer_match:
            return False
        rule = self.answer_match
        if "choices" in rule:
            return bool(set(rule["choices"]) & set(answer.choices or []))
        if "value" in rule:
            return answer.value is not None and float(answer.value) == float(rule["value"])
        if "min" in rule or "max" in rule:
            if answer.value is None:
                return False
            return (("min" not in rule or answer.value >= rule["min"])
                    and ("max" not in rule or answer.value <= rule["max"]))
        return False


class ScenarioText(models.Model):
    scenario = models.ForeignKey(ContextScenario, verbose_name="scénář", on_delete=models.CASCADE,
                                 related_name="texts")
    genotype = models.CharField("genotyp", max_length=16)
    text = models.TextField("text")

    class Meta:
        verbose_name = "text scénáře"
        verbose_name_plural = "texty scénáře"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["scenario", "genotype"],
                                    name="uniq_scenario_genotype"),
        ]

    def __str__(self):
        return f"{self.scenario} – {self.genotype}"


class GeneInteraction(CatalogModel):
    """Kombinace variant. Vyhodnotit lze jen tu, jejíž varianty jsou všechny v panelu."""

    class Status(models.TextChoices):
        HYPOTHESIS = "hypothesis", "Hypotéza (k odbornému posouzení)"
        APPROVED = "approved", "Schváleno"
        REJECTED = "rejected", "Zamítnuto"

    title = models.CharField("název", max_length=300)
    areas = models.JSONField("související oblasti", default=list, blank=True)
    assumption = models.TextField("předpoklad", blank=True,
                                  help_text="Např. „Za předpokladu kombinace ACE DD nebo ID + ACTN3 CC nebo CT“.")
    text = models.TextField("text")
    evidence = models.TextField(
        "důkazy a poznámky k posouzení", blank=True,
        help_text="Co kombinaci dokládá a co chybí; opravy proti původnímu znění (původní text "
                  "zůstává beze změny).")
    variants = models.JSONField("varianty", default=list, blank=True,
                                help_text='rsID všech variant kombinace, např. ["rs1799752", "rs1815739"].')
    status = models.CharField("stav", max_length=12, choices=Status.choices,
                              default=Status.HYPOTHESIS)
    source_card = models.ForeignKey(GeneCard, verbose_name="z karty", on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="interactions")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "interakce variant"
        verbose_name_plural = "interakce variant"
        ordering = ["order", "pk"]

    def __str__(self):
        return self.title[:80]

    def missing_variants(self, panel) -> list[str]:
        """rsID z kombinace, které v panelu nejsou – taková kombinace se vyhodnotit nedá."""
        present = set(panel.items.values_list("variant__rsid", flat=True)) if panel else set()
        return [rs for rs in self.variants if rs not in present]


class CardRevision(TimeStampedModel):
    """
    Záznam o sporném tvrzení nebo o tom, co se má doplnit: původní znění,
    návrh, důvod, zdroj a rozhodnutí. Nic se při revizi neztratí bez záznamu.
    """

    class Decision(models.TextChoices):
        OPEN = "open", "K rozhodnutí"
        REJECTED = "rejected", "Ponechat původní znění"
        ACCEPTED = "accepted", "Upravit podle návrhu"
        REMOVED = "removed", "Vyřadit z karty"

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="revisions")
    part = models.CharField("část karty", max_length=120)
    original = models.TextField("původní znění", blank=True)
    proposal = models.TextField("navrhovaná úprava", blank=True)
    reason = models.TextField("důvod", blank=True)
    source = models.TextField("zdroj", blank=True)
    decision = models.CharField("rozhodnutí", max_length=10, choices=Decision.choices,
                                default=Decision.OPEN)
    decision_note = models.TextField("odůvodnění rozhodnutí", blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)
    decided_by_name = models.CharField(
        "rozhodl (jméno)", max_length=150, blank=True,
        help_text="Kdo rozhodl v jiné instanci, když tu jeho účet není (přenos nastavení).")
    task_key = models.CharField(
        "úkol revize", max_length=200, blank=True, editable=False,
        help_text="Úkol revize krok za krokem, ze kterého záznam o změně textu vznikl – podle "
                  "něj jde změnu vrátit. Platí jen v této instanci (obsahuje čísla řádků).")
    # None = rozhodnutí text karty nezměnilo; "" = text před rozhodnutím byl prázdný.
    text_before = models.TextField(  # noqa: DJ001
        "text před rozhodnutím", null=True, blank=True, editable=False,
        help_text="Text karty před rozhodnutím, když ho rozhodnutí změnilo – kvůli vrácení.")
    reverted = models.BooleanField("vráceno", default=False, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="zapsal",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        verbose_name = "revizní záznam"
        verbose_name_plural = "revizní záznamy"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.card} – {self.part}"

    @property
    def decider_label(self) -> str:
        """Kdo rozhodl: účet, jinak jméno přenesené z jiné instance."""
        return person_label(self.decided_by) or self.decided_by_name

    @property
    def is_undo_record(self) -> bool:
        """Záznam o vrácení rozhodnutí (jen historie, nevrací se)."""
        return self.part.startswith(UNDO_PREFIX)

    @property
    def is_review_change(self) -> bool:
        """Záznam o změně textu (odpověď u genu, revize krok za krokem) – ne sporné tvrzení."""
        return bool(self.task_key) or self.reason.startswith((REVIEW_REASON, ANSWER_REASON,
                                                               *LEGACY_REVIEW_REASONS))

    @property
    def ai_origin(self) -> str:
        """Štítek pro souhrn: rozhodnutí z návrhu AI (přijaté, nebo převzaté a upravené)."""
        note = self.decision_note or ""
        if note.startswith(AI_ACCEPTED):
            return "návrh AI"
        if note.startswith(AI_ADOPTED):
            return "podle návrhu AI"
        return ""


class ReviewProposal(TimeStampedModel):
    """
    Návrh jazykového modelu k jednomu úkolu revize karty (apps/genetics/review.py).
    Model nic neschvaluje: návrh přijímá člověk, po jednom; přijetí se zapíše
    do revizního záznamu i s tím, že šlo o návrh modelu.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Připravuje se"
        READY = "ready", "Připraveno"
        FAILED = "failed", "Nepodařilo se"
        USED = "used", "Přijato"
        DISMISSED = "dismissed", "Odmítnuto"

    card = models.ForeignKey(GeneCard, verbose_name="karta", on_delete=models.CASCADE,
                             related_name="review_proposals")
    task_key = models.CharField("úkol", max_length=200)
    base = models.CharField("otisk úkolu", max_length=32, blank=True,
                            help_text="Pro jaké znění návrh vznikl – po změně textu neplatí.")
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    decision = models.CharField("navržené řešení", max_length=24, blank=True)
    text = models.TextField("navržené znění", blank=True)
    justification = models.TextField("zdůvodnění", blank=True)
    labels = models.JSONField("opírá se o zdroje", default=list, blank=True)
    new_source = models.JSONField("nový zdroj z PubMedu", default=dict, blank=True)
    confidence = models.CharField("jistota", max_length=12, blank=True)
    verify = models.TextField("co ověřit", blank=True)
    issues = models.JSONField("výhrady kontroly", default=list, blank=True,
                              help_text="Návrh s výhradou nejde přijmout jedním klikem.")
    model = models.CharField("model", max_length=120, blank=True)
    error = models.TextField("chyba", blank=True)
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="přijal",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    accepted_at = models.DateTimeField("přijato", null=True, blank=True)

    class Meta:
        verbose_name = "návrh AI k revizi"
        verbose_name_plural = "návrhy AI k revizi"
        constraints = [
            models.UniqueConstraint(fields=["card", "task_key"], name="uniq_review_proposal"),
        ]

    def __str__(self):
        return f"{self.card} – {self.task_key}"

    @property
    def adopted_reason(self) -> str:
        """Zdůvodnění upraveného návrhu – s označením, že je od AI (historie karty)."""
        if not self.justification.strip():
            return ""          # bez zdůvodnění ho napíše člověk – samotné označení nestačí
        who = f"{AI_ADOPTED} ({self.model})" if self.model else AI_ADOPTED
        return f"{who}: {self.justification.strip()}"


class GeneticClient(TimeStampedModel):
    """
    Klient, který je v Genetice v seznamu, a jeho hlavní cíl – jediná otázka, kterou
    zpráva potřebuje. Cíl zapíše laboratoř ve třetím kroku, nebo klient sám v portálu.
    I to, že je někdo v seznamu, je údaj o genetickém vyšetření: záznam leží jen
    v laboratoři (apps/core/entrance.py) a vidí ho jen účet s přístupem ke genetice.
    """

    subject = models.OneToOneField("subjects.Subject", verbose_name="klient",
                                   on_delete=models.CASCADE, related_name="genetic_client")
    goal = models.CharField("hlavní cíl", max_length=64, blank=True,
                            help_text="Kód možnosti otázky „cil“ v dotazníku genetiky.")
    goal_at = models.DateTimeField("cíl zapsán", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="přidal",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        verbose_name = "klient genetiky"
        verbose_name_plural = "klienti genetiky"
        ordering = ["-created_at"]

    def __str__(self):
        return self.subject.code


class GeneticSample(TimeStampedModel):
    """
    Vzorek a výsledek z laboratoře. Soubor s výsledkem se neukládá, jen
    reference a otisk; než se výsledek použije, diagnostik ověří, že
    patří sportovci.
    """

    class Status(models.TextChoices):
        RECEIVED = "received", "Přijato (neověřeno)"
        VERIFIED = "verified", "Ověřeno"
        INVALID = "invalid", "Nevalidní vstup"
        WITHDRAWN = "withdrawn", "Souhlas odvolán – genotypy smazány"

    subject = models.ForeignKey("subjects.Subject", verbose_name="sportovec",
                                on_delete=models.CASCADE, related_name="genetic_samples")
    panel = models.ForeignKey(GenePanel, verbose_name="panel", on_delete=models.PROTECT,
                              related_name="samples")
    provider = models.CharField("laboratoř", max_length=200, blank=True)
    sampled_on = models.DateField("datum odběru", null=True, blank=True)
    reported_on = models.DateField("datum výsledku", null=True, blank=True)
    external_reference = models.CharField("reference laboratoře", max_length=120, blank=True,
                                          help_text="Číslo vzorku nebo výsledku u laboratoře.")
    report_hash = models.CharField("otisk souboru s výsledkem", max_length=64, blank=True)
    consent = models.ForeignKey("subjects.Consent", verbose_name="souhlas",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="genetic_samples")
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.RECEIVED)
    invalid_reason = models.CharField("důvod nevalidity", max_length=255, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="zadal",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="ověřil",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    verified_at = models.DateTimeField("ověřeno", null=True, blank=True)
    note = models.CharField("poznámka", max_length=255, blank=True)

    class Meta:
        verbose_name = "genetický vzorek"
        verbose_name_plural = "genetické vzorky"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.subject.code} – {self.panel} ({self.get_status_display()})"

    @property
    def is_usable(self) -> bool:
        return self.status == self.Status.VERIFIED


class Genotype(TimeStampedModel):
    """Výsledek pro jednu variantu – šifrovaně, zápis laboratoře i kanonický."""

    class Quality(models.TextChoices):
        OK = "ok", "V pořádku"
        UNCLEAR = "unclear", "Nejasný zápis"
        MISSING = "missing", "Chybí"
        FAILED = "failed", "Selhalo"

    sample = models.ForeignKey(GeneticSample, verbose_name="vzorek", on_delete=models.CASCADE,
                               related_name="genotypes")
    variant = models.ForeignKey(GeneVariant, verbose_name="varianta", on_delete=models.PROTECT,
                                related_name="subject_genotypes")
    raw_enc = models.TextField("zápis laboratoře (šifrovaně)", blank=True)
    value_enc = models.TextField("genotyp (šifrovaně)", blank=True)
    quality = models.CharField("kvalita", max_length=8, choices=Quality.choices,
                               default=Quality.OK)
    note = models.CharField("poznámka", max_length=255, blank=True)

    class Meta:
        verbose_name = "genotyp"
        verbose_name_plural = "genotypy"
        ordering = ["variant__order", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["sample", "variant"], name="uniq_sample_variant"),
        ]

    def __str__(self):
        return f"{self.sample.subject.code} – {self.variant.label}"

    def set_values(self, raw: str, value: str | None):
        self.raw_enc = crypto.encrypt(raw or "")
        self.value_enc = crypto.encrypt(value or "")

    @property
    def raw(self) -> str:
        return crypto.decrypt(self.raw_enc)

    @property
    def value(self) -> str:
        return crypto.decrypt(self.value_enc)
