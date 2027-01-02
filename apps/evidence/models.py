"""
Knihovna vědeckých článků.

Hybridní model: kurátorované jádro (vy zařadíte a anotujete) + dávkové
návrhy novinek z PubMedu, které procházejí schválením. Do zprávy se
nedostane nic, co jste neschválil.

Do zprávy vede článek dvěma cestami (apps.rules.evidence):

* přes **pravidlo** – pravidlo, ke kterému je připojený, u měření našlo nález;
* přes **téma** – vztahuje se k ukazateli nebo testu, který se u klienta měřil.
"""

import uuid

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class EvidenceLevel(models.TextChoices):
    META = "meta", "Metaanalýza / systematický přehled"
    RCT = "rct", "Randomizovaná kontrolovaná studie"
    COHORT = "cohort", "Kohortová studie"
    CROSS = "cross", "Průřezová studie"
    CASE = "case", "Kazuistika / série"
    EXPERT = "expert", "Expertní stanovisko"


def pdf_path(instance, filename) -> str:
    """
    Krátké jméno bez diakritiky a mezer. Názvy souborů z vydavatelů bývají
    dlouhé („Brito_et_al._-_2024_-_The_Influence_of…“) a Windows i databáze
    mají na délku cesty limit.
    """
    from django.utils.text import slugify

    stem = slugify(filename.rsplit(".", 1)[0])[:60].strip("-") or "clanek"
    return f"clanky/{stem}.pdf"


class Article(TimeStampedModel):
    class Status(models.TextChoices):
        SUGGESTED = "suggested", "Navrženo (čeká na schválení)"
        APPROVED = "approved", "Zařazeno"
        REJECTED = "rejected", "Zamítnuto"

    title = models.TextField("název")
    authors = models.TextField("autoři", blank=True)
    journal = models.CharField("časopis", max_length=300, blank=True)
    year = models.PositiveSmallIntegerField("rok", null=True, blank=True)
    doi = models.CharField("DOI", max_length=120, blank=True, db_index=True)
    pmid = models.CharField("PMID", max_length=20, blank=True, db_index=True)
    abstract = models.TextField("abstrakt", blank=True)
    url = models.URLField("odkaz", blank=True, max_length=500)

    status = models.CharField("stav", max_length=12, choices=Status.choices,
                              default=Status.SUGGESTED)
    evidence_level = models.CharField("úroveň evidence", max_length=10,
                                      choices=EvidenceLevel.choices, blank=True)

    # Shoda populace. Studie na mužích fotbalistech neospravedlňuje
    # doporučení pro sedmnáctiletou tenistku – zpráva to musí umět říct.
    sports = models.ManyToManyField("subjects.Sport", verbose_name="sporty", blank=True,
                                    related_name="articles",
                                    help_text="Ve kterých sportech studie vznikla.")
    population_sport = models.CharField("jiný sport", max_length=120, blank=True,
                                        help_text="Sport, který v katalogu není (např. baseball).")
    population_sex = models.CharField("populace – pohlaví", max_length=1, blank=True,
                                      choices=[("F", "Ženy"), ("M", "Muži"), ("B", "Obě")])
    population_age_min = models.PositiveSmallIntegerField("populace – věk od",
                                                          null=True, blank=True)
    population_age_max = models.PositiveSmallIntegerField("populace – věk do",
                                                          null=True, blank=True)
    population_level = models.CharField("populace – úroveň", max_length=60, blank=True)
    sample_size = models.PositiveIntegerField("velikost vzorku", null=True, blank=True)

    # Co z článku dostane jazykový model: krátké, člověkem ověřené shrnutí.
    # Celý abstrakt model nedostává – vykládal by si ho po svém.
    key_finding = models.TextField(
        "hlavní zjištění pro praxi", blank=True,
        help_text="1–3 věty: co studie zjistila a co to znamená pro testování nebo trénink. "
                  "Tohle dostane jazykový model, když článek cituje.")
    limitations = models.TextField(
        "omezení", blank=True,
        help_text="Na co si dát pozor: malý vzorek, jiná populace, jen korelace…")
    curator_note = models.TextField("interní poznámka kurátora", blank=True,
                                    help_text="Pro laboratoř; model ji dostane, jen když "
                                              "chybí hlavní zjištění.")
    tags = models.JSONField("štítky", default=list, blank=True)

    # Témata: ke kterým ukazatelům a testům se článek vztahuje. Takový
    # článek dostane model i bez pravidla, když se ukazatel u klienta měřil.
    metrics = models.ManyToManyField("catalog.MetricDef", verbose_name="ukazatele",
                                     blank=True, related_name="articles")
    protocols = models.ManyToManyField("catalog.Protocol", verbose_name="testy",
                                       blank=True, related_name="articles")

    # PDF článku jen pro interní potřebu laboratoře (a pro AI návrh). Ukládá
    # se jen na přání – licence článků jeho sdílení často nedovolují.
    pdf = models.FileField("PDF článku", upload_to=pdf_path, max_length=255, blank=True)
    # Text uloženého PDF, jak ho přečetl Docling (tabulky, sken) při zpracování AI – AI
    # i kontrola vět pak čtou totéž a pomalé čtení proběhne jednou (pdf_reader). Platí jen
    # pro PDF se stejným otiskem; s katalogem se nepřenáší (patří k PDF, které se nepřenáší).
    pdf_text = models.TextField("přečtený text PDF", blank=True)
    pdf_cteni = models.JSONField("jak se PDF četlo", null=True, blank=True)

    # Návrh hlavního zjištění, omezení a populace od jazykového modelu.
    # Do polí článku se dostane až tím, že ho kurátor zkontroluje a uloží –
    # do té doby ho zprávy nevidí.
    ai_draft = models.JSONField("návrh od AI", null=True, blank=True)
    # Hranice pro rozhodnutí a poznatky, které AI vypsala při zpracování článku z jeho
    # textu – s doslovnou větou ověřenou proti celému textu (apps/evidence/ai_draft.py).
    # Uložením formuláře nezmizí: jsou z nich návrhy pravidel a poznatků po zařazení
    # článku, i když PDF v aplikaci uložené není.
    ai_podklady = models.JSONField("podklady AI pro pravidla a poznatky", null=True, blank=True)
    # Co s tím metodik udělal na stránce Co jsme v článku našli (apps/evidence/findings.py):
    # rozhodnutí u jednotlivých nálezů (použito, nepoužito – kdo a kdy), vlastní doplněné
    # informace a kdo článek dokončil. Jen celá jména, ne přihlašovací.
    nalezy = models.JSONField("rozhodnutí o nálezech z článku", null=True, blank=True)
    ai_writing_model = models.CharField("návrh píše model", max_length=120, blank=True)
    ai_writing_started_at = models.DateTimeField("návrh se začal psát", null=True, blank=True)
    # Co model právě navrhuje: "" = hlavní zjištění, omezení a populaci (krok 3),
    # "temata" = ukazatele, testy a pravidla, u kterých se článek použije (krok 5).
    ai_writing_part = models.CharField("co model navrhuje", max_length=10, blank=True)

    # Embedding pro sémantické vyhledávání (fáze 4, pgvector).
    # embedding = VectorField(dimensions=1536, null=True, blank=True)

    class Meta:
        verbose_name = "článek"
        verbose_name_plural = "články"
        ordering = ["-year", "title"]

    def __str__(self):
        # „Novák J (2022): Název“; chybějící autor nebo rok se vynechá (článek z PDF bez údajů)
        first_author = self.authors.split(",")[0].strip() if self.authors else ""
        title = self.title[:70]
        if first_author:
            return f"{first_author} ({self.year}): {title}" if self.year else f"{first_author}: {title}"
        return f"{title} ({self.year})" if self.year else title

    @property
    def short_cite(self) -> str:
        """„Novák J (2022)“ – krátký odkaz na článek (u zdůvodnění testu)."""
        first_author = self.authors.split(",")[0].strip() if self.authors else ""
        name = first_author or self.title[:40]
        return f"{name} ({self.year})" if self.year else name

    @property
    def card_genes(self) -> list[str]:
        """Geny karet, které článek citují jako zdroj nebo důkaz (vazba na kartu je téma)."""
        genes = {s.card.variant.gene for s in self.gene_sources.all()}
        genes |= {e.card.variant.gene for e in self.gene_evidence.all()}
        return sorted(genes)

    @property
    def evidence_rank(self) -> int:
        """Pořadí podle síly důkazu (metaanalýza první) – kvůli výběru článků k tématu."""
        order = list(EvidenceLevel.values)
        return order.index(self.evidence_level) if self.evidence_level in order else len(order)

    def sport_names(self) -> list[str]:
        """Sporty studie: z katalogu i volným textem."""
        names = [sport.name.lower() for sport in self.sports.all()] if self.pk else []
        if self.population_sport:
            names.append(self.population_sport)
        return names

    def has_sport(self, sport) -> bool:
        if sport is None:
            return False
        if self.pk and any(s.pk == sport.pk for s in self.sports.all()):
            return True
        return bool(self.population_sport
                    and sport.name.casefold() in self.population_sport.casefold())

    def population_text(self, *, catalog_sports: bool = True) -> str:
        """Populace studie slovy: „fotbal, muži, 18–30 let, n = 42“."""
        bits = (self.sport_names() if catalog_sports
                else [self.population_sport] if self.population_sport else [])
        if self.population_sex == "F":
            bits.append("ženy")
        elif self.population_sex == "M":
            bits.append("muži")
        if self.population_age_min or self.population_age_max:
            bits.append(f"{self.population_age_min or '?'}–{self.population_age_max or '?'} let")
        if self.population_level:
            bits.append(self.population_level)
        if self.sample_size:
            bits.append(f"n = {self.sample_size}")
        return ", ".join(bits)

    @property
    def ai_writing(self) -> bool:
        return self.ai_writing_started_at is not None

    @property
    def ai_draft_ready(self) -> bool:
        return bool(self.ai_draft) and "chyba" not in self.ai_draft

    @property
    def population_without_sports(self) -> str:
        """Populace bez sportů z katalogu – ty má seznam článků jako zvláštní štítky."""
        return self.population_text(catalog_sports=False)

    def matches_population(self, subject, day=None) -> bool:
        """Sedí studie na tohoto klienta (věk v den ``day``)? Pokud ne, zpráva to uvede."""
        if self.population_sex and self.population_sex != "B":
            if subject.sex != self.population_sex:
                return False
        age = subject.age_on(day)
        if age is not None:
            if self.population_age_min and age < self.population_age_min:
                return False
            if self.population_age_max and age > self.population_age_max:
                return False
        return True


    @property
    def states_age(self) -> bool:
        return bool(self.population_age_min and self.population_age_max)

    def covers(self, subject, day=None) -> bool:
        """
        Smí klient dostat plán ze studie? Jen když na něj sedí její pohlaví i věk. U dítěte musí
        studie věk uvádět – co fungovalo dospělým, mu aplikace nepředepíše.
        """
        age = subject.age_on(day)
        if age is None or not self.matches_population(subject, day):
            return False
        return age >= 18 or self.states_age


class Insight(TimeStampedModel):
    """
    Poznatek z článku – jedna věc, kterou studie říká a kterou zpráva smí použít.

    Dva druhy: **co ve sportu rozhoduje** (vztah schopnosti k výkonu v daném sportu –
    podklad pro nároky sportu a pro větu „proč na tom záleží“) a **co funguje
    v tréninku** (jaký trénink schopnost rozvíjí – podklad pro směr doporučení).

    Poznatek navrhne model (s doslovnou větou ze zdroje, kterou aplikace ověří) nebo
    člověk; do zpráv jde až **schválený** – schvaluje metodik sportu, obecný poznatek
    správce nebo metodik se všemi sporty. Znění pro klienta je bez čísel a bez
    dávkování, říká směr. K poznatku o tréninku jde přidat **plán** (co dělat, kolikrát
    týdně, jak dlouho): dostane ho jen klient, na kterého sedí lidé ze studie.
    """

    class Kind(models.TextChoices):
        DEMAND = "naroky", "Co ve sportu rozhoduje"
        TRAINING = "trenink", "Co funguje v tréninku"

    class Status(models.TextChoices):
        PROPOSED = "navrh", "návrh"
        APPROVED = "schvaleno", "schválený"
        REJECTED = "zamitnuto", "zamítnutý"

    class Source(models.TextChoices):
        AI = "ai", "návrh modelu"
        MANUAL = "rucne", "zapsáno ručně"
        SEED = "podklad", "návrh z podkladů aplikace"

    uid = models.UUIDField("identifikátor", default=uuid.uuid4, unique=True, editable=False,
                           help_text="Stálý klíč pro přenos katalogu mezi počítači.")
    article = models.ForeignKey(Article, verbose_name="článek", on_delete=models.CASCADE,
                                related_name="insights")
    kind = models.CharField("druh", max_length=10, choices=Kind.choices)
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, null=True, blank=True,
                              related_name="insights",
                              help_text="Prázdné = obecný poznatek pro všechny sporty.")
    ability = models.ForeignKey("catalog.Ability", verbose_name="schopnost",
                                on_delete=models.PROTECT, null=True, blank=True,
                                related_name="insights")
    statement = models.TextField(
        "co studie zjistila",
        help_text="Česky, jednou až dvěma větami; čísla ze studie sem patří. Pro laboratoř "
                  "a zprávu pro lékaře.")
    client_text = models.TextField(
        "znění pro klienta",
        help_text="U „co ve sportu rozhoduje“: proč na schopnosti ve sportu záleží. "
                  "U „co funguje“: směr tréninku. Bez čísel a bez dávkování.")
    plan = models.TextField(
        "tréninkový plán pro klienta", blank=True,
        help_text="Jen u „co funguje“: co přesně dělat, kolikrát týdně a jak dlouho – podle "
                  "studie. Dostane ho klient, na kterého sedí věk a pohlaví lidí ve studii.")
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="který výsledek plán zlepší",
                               on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="+")
    effect = models.FloatField("o kolik procent se ve studii zlepšil", null=True, blank=True)
    quote = models.TextField("doslovná věta ze zdroje", blank=True,
                             help_text="Přesně jak v článku stojí – podle ní se poznatek ověřuje.")
    quote_verified = models.BooleanField(
        "věta nalezena v textu článku", default=False,
        help_text="Aplikace větu našla v abstraktu nebo v textu PDF (při návrhu a při uložení).")
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.PROPOSED, db_index=True)
    reason = models.TextField("poznámka k rozhodnutí", blank=True)
    source = models.CharField("původ", max_length=10, choices=Source.choices,
                              default=Source.MANUAL)
    ai_model = models.CharField("model", max_length=120, blank=True)
    proposed_by_name = models.CharField("navrhl (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodl (jméno)", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)

    class Meta:
        verbose_name = "poznatek z článku"
        verbose_name_plural = "poznatky z článků"
        ordering = ["status", "-created_at"]
        indexes = [models.Index(fields=["status", "kind"])]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.client_text[:60]}"

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    @property
    def is_training(self) -> bool:
        return self.kind == self.Kind.TRAINING

    @property
    def decider_label(self) -> str:
        if self.decided_by_name:
            return self.decided_by_name
        return self.decided_by.get_username() if self.decided_by_id else ""


class InsightRun(TimeStampedModel):
    """
    Běh návrhů poznatků pomocí AI (apps.evidence.insight_ai): z jednoho článku, nebo ze
    zařazených článků sportu, které ještě poznatky nemají. Provozní záznam – co se prošlo,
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
    article = models.ForeignKey(Article, verbose_name="článek", on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="+")
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    model = models.CharField("model", max_length=200, blank=True)
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.RUNNING, db_index=True)
    articles = models.PositiveSmallIntegerField("prošlých článků", default=0)
    proposed = models.PositiveSmallIntegerField("návrhů", default=0)
    discarded = models.JSONField("zahozené návrhy", default=list, blank=True,
                                 help_text="[{\"clanek\", \"text\", \"duvod\"}] – co neprošlo "
                                           "kontrolou.")
    notes = models.JSONField("poznámky", default=list, blank=True,
                             help_text="Po článcích: bez poznatku, chyba modelu…")
    error = models.TextField("chyba", blank=True)
    finished_at = models.DateTimeField("dokončeno", null=True, blank=True)

    class Meta:
        verbose_name = "běh návrhů poznatků"
        verbose_name_plural = "běhy návrhů poznatků"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Návrhy poznatků {self.created_at:%d.%m.%Y %H:%M} – {self.target_label}"

    @property
    def target_label(self) -> str:
        if self.article_id:
            return f"článek {self.article}"
        return f"články pro {self.sport.phrase}" if self.sport_id else "články"

    @property
    def is_running(self) -> bool:
        return self.status == self.Status.RUNNING


class Justification(TimeStampedModel):
    """
    Zdůvodnění metodiky z článku – co článek dokládá o testu laboratoře (Články → článek
    → Zdůvodnění metodiky; u testu v Metodice testování → Další nastavení → Testy).

    Tři otázky, na které metodik testu odpovídá literaturou: **proč tento test** (co
    měří a proč na tom záleží), **jak se měří** (postup) a **jak přesně měří**
    (opakovatelnost, chyba měření). Vždy s doslovnou větou z článku. Navrhne ho AI při
    zpracování článku nebo člověk; platí po schválení metodikem odpovědným za produkt
    (nebo správcem). Do zpráv pro klienty nejde – je to podklad metodiky.
    """

    class Kind(models.TextChoices):
        PURPOSE = "proc", "Proč tento test"
        PROCEDURE = "postup", "Jak se měří"
        PRECISION = "presnost", "Jak přesně měří"

    class Status(models.TextChoices):
        PROPOSED = "navrh", "návrh"
        APPROVED = "schvaleno", "platí"
        REJECTED = "zamitnuto", "vyřazeno"

    class Source(models.TextChoices):
        AI = "ai", "vypsala AI z článku"
        MANUAL = "rucne", "zapsáno ručně"

    uid = models.UUIDField("identifikátor", default=uuid.uuid4, unique=True, editable=False,
                           help_text="Stálý klíč pro přenos katalogu mezi počítači.")
    article = models.ForeignKey(Article, verbose_name="článek", on_delete=models.CASCADE,
                                related_name="justifications")
    protocol = models.ForeignKey("catalog.Protocol", verbose_name="test",
                                 on_delete=models.CASCADE, related_name="justifications")
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="ukazatel",
                               on_delete=models.CASCADE, null=True, blank=True,
                               related_name="justifications",
                               help_text="Prázdné = týká se celého testu.")
    kind = models.CharField("otázka", max_length=10, choices=Kind.choices)
    statement = models.TextField("co článek dokládá",
                                 help_text="Česky jednou až dvěma větami; čísla jen ta, "
                                           "která stojí ve větě z článku.")
    quote = models.TextField("doslovná věta z článku", blank=True)
    quote_verified = models.BooleanField(
        "věta nalezena v textu článku", default=False,
        help_text="Aplikace větu našla v abstraktu nebo v textu PDF.")
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.PROPOSED, db_index=True)
    reason = models.TextField("poznámka k rozhodnutí", blank=True)
    source = models.CharField("původ", max_length=10, choices=Source.choices,
                              default=Source.MANUAL)
    ai_model = models.CharField("model", max_length=120, blank=True)
    proposed_by_name = models.CharField("navrhl (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodl (jméno)", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)

    class Meta:
        verbose_name = "zdůvodnění metodiky"
        verbose_name_plural = "zdůvodnění metodiky"
        ordering = ["status", "kind", "-created_at"]

    def __str__(self):
        return f"{self.protocol.name} – {self.get_kind_display()}: {self.statement[:60]}"

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    @property
    def is_proposed(self) -> bool:
        return self.status == self.Status.PROPOSED

    @property
    def subject_label(self) -> str:
        """„CMJ – Výška výskoku“, nebo jen název testu (i když se ukazatel jmenuje stejně)."""
        if self.metric_id and self.metric.name.lower() != self.protocol.name.lower():
            return f"{self.protocol.name} – {self.metric.name}"
        return self.protocol.name

    @property
    def metric_label(self) -> str:
        """Ukazatel u zdůvodnění na stránce testu – jen když není totéž co test."""
        if self.metric_id and self.metric.name.lower() != self.protocol.name.lower():
            return self.metric.name
        return ""

    @property
    def decider_label(self) -> str:
        if self.decided_by_name:
            return self.decided_by_name
        return self.decided_by.get_username() if self.decided_by_id else ""
