"""
Zprávy a jejich předání.

Vydaná zpráva je nevratná: jakmile ji převezme poskytovatel zdravotních
služeb, stává se součástí jeho dokumentace a drží se tam podle jeho
pravidel. Oprava se proto řeší vydáním NOVÉ verze, nikdy přepsáním.

Smazat jde jen koncept – zprávu, která nikdy nebyla vydaná. Vydanou zprávu
nesmaže nikdo; vydanou omylem lze stáhnout z oběhu: zmizí z portálu
klienta i trenéra, v laboratoři zůstane v archivu s důvodem.

Zpráva obsahuje výhradně výsledky funkčního testování a končí větou,
která přenáší posouzení kontraindikací na ošetřujícího lékaře.
"""

import hashlib
import json

from django.conf import settings
from django.db import models

from apps.core.models import OrgScopedModel, TimeStampedModel

DISCLAIMER = (
    "Uvedená doporučení vycházejí výhradně z výsledků funkčního testování. "
    "Jejich zařazení je podmíněno posouzením zdravotního stavu a případných "
    "kontraindikací ošetřujícím lékařem."
)


class Audience(models.TextChoices):
    """Pro koho je zpráva – podle toho model volí jazyk, hloubku a strukturu."""

    ATHLETE = "sportovec", "Klient"
    COACH = "trener", "Trenér"
    CLINICIAN = "lekar", "Lékař / fyzioterapeut"


# „pro koho“ ve 4. pádě – do nadpisů a odkazů
AUDIENCE_FOR = {Audience.ATHLETE: "pro klienta", Audience.COACH: "pro trenéra",
                Audience.CLINICIAN: "pro lékaře / fyzioterapeuta"}


def period_text(first, last) -> str:
    """„1. 1. 2026 – 30. 6. 2026“ – období souhrnu a týmové zprávy na stránkách a v e‑mailu."""
    return " – ".join(f"{d.day}. {d.month}. {d.year}" for d in (first, last))


class Report(OrgScopedModel):
    class Kind(models.TextChoices):
        TESTING = "testovani", "Z funkčního testování"
        GENETICS = "genetika", "Z genetického vyšetření"
        PERIOD = "obdobi", "Souhrn za období"

    class Status(models.TextChoices):
        DRAFT = "draft", "Rozepsaná"
        RELEASED = "released", "Vydaná"
        SUPERSEDED = "superseded", "Nahrazená novější verzí"
        WITHDRAWN = "withdrawn", "Stažená z oběhu"

    class Rating(models.TextChoices):
        GOOD = "dobry", "Dobrý, stačily drobnosti"
        USABLE = "pouzitelny", "Použitelný, ale bylo co opravit"
        REWRITTEN = "prepsano", "Nepoužitelný, bylo třeba ho přepsat"

    subject = models.ForeignKey("subjects.Subject", verbose_name="klient",
                                on_delete=models.PROTECT, related_name="reports")
    session = models.ForeignKey("measurements.TestSession", verbose_name="testovací den",
                                on_delete=models.PROTECT, related_name="reports",
                                null=True, blank=True)
    kind = models.CharField("druh", max_length=10, choices=Kind.choices, default=Kind.TESTING)
    # Genetická zpráva: z ověřeného vzorku a (nejnovějšího) dotazníku genetiky.
    genetic_sample = models.ForeignKey("genetics.GeneticSample", verbose_name="genetický vzorek",
                                       on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="reports")
    questionnaire_response = models.ForeignKey(
        "measurements.QuestionnaireResponse", verbose_name="vyplněný dotazník",
        on_delete=models.SET_NULL, null=True, blank=True, related_name="reports")
    # Souhrn za období: víc testovacích dnů klienta mezi dvěma daty.
    period_from = models.DateField("období od", null=True, blank=True)
    period_to = models.DateField("období do", null=True, blank=True)
    report_number = models.CharField("číslo zprávy", max_length=40, unique=True)
    version = models.PositiveSmallIntegerField("verze", default=1)
    supersedes = models.ForeignKey("self", verbose_name="nahrazuje", on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="superseded_by")

    status = models.CharField("stav", max_length=12, choices=Status.choices,
                              default=Status.DRAFT)
    audience = models.CharField("pro koho", max_length=10, choices=Audience.choices,
                                default=Audience.COACH)
    title = models.CharField("název", max_length=200, default="Zpráva z funkčního testování")
    summary = models.TextField("souhrn", blank=True)
    custom_note = models.TextField("vlastní komentář", blank=True)
    disclaimer = models.TextField("doložka", default=DISCLAIMER)
    # Zpráva je standardně pod pseudonymem. Jméno se do ní dá přidat jen
    # vědomě a jen rukou, která ho smí vidět; zprávu se jménem pak v aplikaci
    # otevřou zase jen takové role.
    show_name = models.BooleanField(
        "jméno klienta ve zprávě", default=False,
        help_text="Zpráva uvede vedle kódu i jméno klienta. Otevřít ji pak v aplikaci "
                  "smějí jen uživatelé, kteří jméno smějí vidět (správce, laborant).")

    # Otisk pro rekonstrukci: proč zpráva říká to, co říká.
    rules_version = models.TextField("verze sady pravidel", blank=True)
    llm_model = models.CharField("text sestavil", max_length=80, blank=True,
                                 help_text="Název jazykového modelu, nebo „šablona“.")
    generation_note = models.TextField("poznámka ke vzniku textu", blank=True,
                                       help_text="Proč se model nepoužil, pokud se "
                                                 "nepoužil – např. odmítnutý text.")
    input_fingerprint = models.CharField("otisk vstupů", max_length=64, blank=True)
    # Skladba zprávy: bloky v pořadí, zapnutí, volby, u povinných částí důvod skrytí
    # (apps.reports.blocks). Prázdná = výchozí skladba (dosavadní pevná podoba).
    composition = models.JSONField("skladba zprávy", null=True, blank=True)
    composition_source = models.CharField(
        "skladba podle", max_length=150, blank=True,
        help_text="Šablona, podle které skladba vznikla (a zda ji metodik u zprávy upravil).")
    # Články, které model u zprávy dostal, v pořadí jejich čísel [1], [2]…
    # Zafixují se při vzniku konceptu, aby čísla v souhrnu i v návrhu
    # doporučení ukazovala na tytéž články, i když se knihovna mezitím změní.
    literature = models.JSONField("literatura ke zprávě", null=True, blank=True)

    # Úpravy člověkem. Text od modelu je návrh: diagnostik ho smí opravit
    # a za vydaný text odpovídá on. Původní verze se schovává kvůli
    # dohledatelnosti, co napsal model a co člověk.
    summary_generated = models.TextField("souhrn, jak vznikl", blank=True)
    summary_edited = models.BooleanField("souhrn upraven diagnostikem", default=False)
    note_ai_model = models.CharField(
        "návrh doporučení připravil", max_length=80, blank=True,
        help_text="Model, který navrhl text komentáře; prázdné = psal jen člověk.")
    note_pending_review = models.BooleanField(
        "návrh od modelu čeká na kontrolu", default=False,
        help_text="Dokud diagnostik návrh neprojde a neuloží, zprávu nelze vydat.")
    # Zpětná vazba k textu od modelu – podle ní se ladí pokyny a vybírá model.
    ai_rating = models.CharField("hodnocení textu od AI", max_length=10, blank=True,
                                 choices=Rating.choices)
    ai_rating_note = models.CharField("co bylo špatně", max_length=300, blank=True)
    is_example = models.BooleanField(
        "vzorová zpráva", default=False,
        help_text="Model dostane souhrn této zprávy jako ukázku stylu u podobných zpráv.")
    in_test_set = models.BooleanField(
        "ve zkušební sadě", default=False,
        help_text="Na zprávách ve zkušební sadě se porovnávají modely a pokyny.")
    # Psaní souhrnu na pozadí: velký model může psát i minuty a stránka
    # na něj nemusí čekat. Dokud model píše, zprávu nejde upravit ani vydat.
    class Writing(models.TextChoices):
        NONE = "", "hotovo"
        RUNNING = "pise", "model píše souhrn"

    writing = models.CharField("psaní souhrnu", max_length=8, blank=True,
                               choices=Writing.choices, default=Writing.NONE)
    writing_model = models.CharField("píše model", max_length=120, blank=True)
    writing_started_at = models.DateTimeField("psaní začalo", null=True, blank=True)
    rendered_html = models.TextField(
        "podoba při vydání", blank=True,
        help_text="Snímek zprávy pořízený při vydání; vydaná zpráva se už nepřepočítává.")
    rendered_web = models.TextField(
        "živá verze při vydání", blank=True,
        help_text="Webová podoba pro portál (telefon, interaktivní grafy) zmrazená při vydání.")
    # Návrh skladby od modelu (bloky, důvody, věty pod grafy) a jak o něm metodik rozhodl.
    # Skladbu sám nemění – změní ji až přijetí (proposal.accept).
    composition_proposal = models.JSONField(
        "návrh skladby od modelu", null=True, blank=True,
        help_text="Poslední návrh skladby od jazykového modelu: bloky, důvody, věty pod grafy "
                  "a jak o něm metodik rozhodl.")
    summary_skladba = models.CharField(
        "skladba při psaní souhrnu", max_length=32, blank=True,
        help_text="Otisk částí skladby, které určují fakta pro souhrn (blocks.facts_signature). "
                  "Když se liší od dnešní skladby, souhrn vznikl z jiných faktů.")
    summary_facts = models.CharField(
        "fakta při psaní souhrnu", max_length=32, blank=True,
        help_text="Otisk faktů, ze kterých souhrn vznikl (adjust.facts_fingerprint). Když se "
                  "liší od dnešních – opravená hodnota, přepočtené nálezy, úprava zprávy –, "
                  "souhrn je ze starších dat.")
    # Úpravy diagnostika jen pro tuto zprávu: skryté nebo přeformulované nálezy a doporučení
    # z pravidel, vlastní znění vět a popisů, skryté ukazatele (apps.reports.adjust, edits).
    adjustments = models.JSONField(
        "úpravy ve zprávě", default=dict, blank=True,
        help_text="Úpravy zprávy diagnostikem: co, kdo a kdy; původní znění zůstává u úpravy. "
                  "Nová verze zprávy je převezme, kde to jde.")
    # Kroky zpět na stránce zprávy (apps.reports.edits): co která změna přepsala. Jen u konceptu.
    edit_steps = models.JSONField("kroky zpět", default=list, blank=True)
    # Nálezy, doporučení a citace, jak byly při vydání. Detail zprávy je
    # ukazuje odsud – ne přepočítané podle dnešních pravidel a knihovny.
    snapshot = models.JSONField("nálezy a citace při vydání", null=True, blank=True)
    # Závěr „Co to znamená pro váš sport“ tak, jak ho upravil diagnostik: čtyři seznamy vět
    # (silne, rezervy, priority, priste). Prázdné = závěr se sestavuje z nároků sportu
    # a z dat zprávy (apps.analytics.sport_profile) a mění se s nimi.
    conclusion = models.JSONField("závěr pro sport – úpravy diagnostika", default=dict, blank=True)

    # Jedna práce pro všechny čtenáře (apps.reports.readers): koncept je jeden, čtenáři se
    # zaškrtnou a každý při vydání dostane svou zprávu ve své podobě.
    readers = models.JSONField(
        "komu zpráva půjde", default=list, blank=True,
        help_text="Čtenáři zaškrtnutí u konceptu. Prázdné = výchozí: klient, a když sdílí "
                  "výsledky s trenérem, i trenér.")
    reader_compositions = models.JSONField(
        "vlastní skladba pro další čtenáře", default=dict, blank=True,
        help_text="Skladba upravená u tohoto konceptu pro jiného čtenáře, než je hlavní: "
                  "{čtenář: {skladba, podle}}. Jinak platí šablona nebo výchozí skladba.")
    # Co má klient dělat (apps.reports.advice): vybraná nabídnutá doporučení mimo pravidla –
    # priorita sportu, minulá zpráva, návrh modelu. Doporučení z pravidel se odškrtávají
    # jako úprava zprávy (adjustments), vlastní text je v komentáři.
    advice = models.JSONField(
        "vybraná doporučení", null=True, blank=True,
        help_text="[{klic, text, zdroj}]; prázdné (null) = ještě se nevybíralo a platí výchozí "
                  "výběr.")
    advice_offer = models.JSONField(
        "návrh doporučení od modelu", default=dict, blank=True,
        help_text="Doporučení, která navrhl jazykový model – jen nabídka k zaškrtnutí.")
    pdf = models.FileField("PDF", upload_to="reports/%Y/%m/", blank=True)
    data_json = models.FileField("strojově čitelná příloha", upload_to="reports/%Y/%m/",
                                 blank=True)

    auto_created = models.BooleanField("koncept vznikl sám", default=False)
    notified_at = models.DateTimeField("upozornění e-mailem odesláno", null=True, blank=True)
    notified_count = models.PositiveSmallIntegerField("počet adres upozornění", default=0)
    opened_at = models.DateTimeField("poprvé otevřeno v portálu", null=True, blank=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="otevřel",
                                  on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="+")
    released_at = models.DateTimeField("vydáno", null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="vydal",
                                    on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="released_reports")
    # Stažení z oběhu: zpráva vydaná omylem nebo s chybou. Zůstává v archivu
    # laboratoře, v portálu ji klient ani trenér nevidí.
    withdrawn_at = models.DateTimeField("staženo z oběhu", null=True, blank=True)
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="stáhl",
                                     on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="withdrawn_reports")
    withdrawn_reason = models.CharField("důvod stažení", max_length=500, blank=True)

    class Meta:
        verbose_name = "zpráva"
        verbose_name_plural = "zprávy"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.report_number} ({self.subject.code})"

    @property
    def edits(self) -> dict:
        """Úpravy platné pro čtenáře téhle zprávy (společné, a má-li vlastní, místo nich ty)."""
        from . import adjust

        return adjust.for_reader(self.adjustments, self.audience)

    @property
    def common_edits(self) -> dict:
        """Úpravy společné všem čtenářům – podklad pro text, který čtou všichni."""
        from . import adjust

        return adjust.for_reader(self.adjustments)

    @property
    def is_editable(self) -> bool:
        return self.status == self.Status.DRAFT

    @property
    def is_withdrawn(self) -> bool:
        return self.status == self.Status.WITHDRAWN

    @property
    def can_delete(self) -> bool:
        """Smazat jde jen koncept (nikdy nevydaná zpráva), a ne když ho model právě píše."""
        return self.status == self.Status.DRAFT and not self.is_writing

    @property
    def is_genetic(self) -> bool:
        return self.kind == self.Kind.GENETICS

    @property
    def is_period(self) -> bool:
        return self.kind == self.Kind.PERIOD

    @property
    def period_text(self) -> str:
        if not self.is_period or not self.period_from:
            return ""
        return period_text(self.period_from, self.period_to)

    @property
    def is_writing(self) -> bool:
        return self.writing == self.Writing.RUNNING and not self.writing_stalled

    @property
    def writing_stalled(self) -> bool:
        """Psaní, které se nedokončilo (aplikace se mezitím restartovala apod.)."""
        if self.writing != self.Writing.RUNNING or self.writing_started_at is None:
            return False
        from django.utils import timezone

        from .ai_models import timeout_for

        limit = 2 * timeout_for(self.writing_model) + 120
        return (timezone.now() - self.writing_started_at).total_seconds() > limit

    @property
    def audience_for(self) -> str:
        return AUDIENCE_FOR.get(self.audience, "")

    @property
    def written_by_model(self) -> bool:
        return bool(self.llm_model) and self.llm_model != "šablona"

    @property
    def text_author(self) -> str:
        """Kdo napsal text zprávy – do patičky a na stránku vydané zprávy."""
        return self.llm_model if self.written_by_model else "aplikace z výsledků"

    @property
    def rewrite_share(self) -> float | None:
        """Kolik textu od modelu diagnostik změnil (0 = nic, 1 = všechno)."""
        if not self.written_by_model or not self.summary_generated:
            return None
        from difflib import SequenceMatcher

        return 1 - SequenceMatcher(None, self.summary_generated, self.summary).ratio()

    def compute_fingerprint(self, inputs: dict) -> str:
        """Otisk vstupů, ze kterých zpráva vznikla."""
        payload = json.dumps(inputs, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()


class ReportSeries(models.Model):
    """
    Nejvyšší už použité pořadové číslo v číselné řadě zpráv (např. „FT-2026-“).

    Zapisuje se při smazání konceptu: jeho číslo se už nepřidělí, aby jedno
    číslo nikdy neoznačovalo dva různé dokumenty. Mezeru v řadě vysvětlí
    záznam o smazání v auditu.
    """

    organization = models.ForeignKey("core.Organization", verbose_name="organizace",
                                     on_delete=models.CASCADE, related_name="report_series")
    prefix = models.CharField("řada", max_length=40, help_text="Např. FT-2026-.")
    last = models.PositiveIntegerField("poslední použité číslo", default=0)

    class Meta:
        verbose_name = "číselná řada zpráv"
        verbose_name_plural = "číselné řady zpráv"
        constraints = [
            models.UniqueConstraint(fields=["organization", "prefix"], name="uniq_report_series"),
        ]

    def __str__(self):
        return f"{self.prefix}{self.last:04d}"


class ReportDelivery(TimeStampedModel):
    """
    Záznam o předání. Vydání je vědomý krok s potvrzením, ne tlačítko
    "stáhnout PDF".
    """

    class Channel(models.TextChoices):
        SECURE_LINK = "link", "Zabezpečený odkaz"
        HANDOVER = "handover", "Osobní předání"
        API = "api", "Rozhraní"

    report = models.ForeignKey(Report, verbose_name="zpráva", on_delete=models.PROTECT,
                               related_name="deliveries")
    recipient = models.CharField("příjemce", max_length=200)
    channel = models.CharField("kanál", max_length=12, choices=Channel.choices,
                               default=Channel.SECURE_LINK)
    delivered_at = models.DateTimeField("předáno")
    delivered_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="předal",
                                     on_delete=models.PROTECT, related_name="deliveries")
    consent_verified = models.BooleanField("souhlas s předáním ověřen", default=False)
    acknowledged_at = models.DateTimeField("potvrzeno příjemcem", null=True, blank=True)
    note = models.CharField("poznámka", max_length=255, blank=True)

    class Meta:
        verbose_name = "předání zprávy"
        verbose_name_plural = "předání zpráv"
        ordering = ["-delivered_at"]

    def __str__(self):
        return f"{self.report.report_number} -> {self.recipient}"


class RecommendationReview(TimeStampedModel):
    """
    Plnění doporučení z minulé zprávy, posouzené při dalším testovacím dni.
    Jedno posouzení na doporučení (index v seznamu z pravidel; −1 je komentář
    diagnostika). Text se opisuje, aby posouzení dávalo smysl i po nové verzi.
    """

    class Status(models.TextChoices):
        FOLLOWED = "plnilo", "plnilo se"
        PARTLY = "castecne", "částečně"
        NOT = "neplnilo", "neplnilo se"
        UNKNOWN = "nelze", "nelze říct"

    session = models.ForeignKey("measurements.TestSession", verbose_name="testovací den",
                                on_delete=models.CASCADE, related_name="recommendation_reviews")
    report = models.ForeignKey(Report, verbose_name="minulá zpráva", on_delete=models.CASCADE,
                               related_name="follow_ups")
    index = models.SmallIntegerField("pořadí doporučení")
    text = models.TextField("doporučení")
    status = models.CharField("plnění", max_length=10, choices=Status.choices)
    note = models.CharField("poznámka", max_length=200, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="posoudil",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    class Meta:
        verbose_name = "plnění doporučení"
        verbose_name_plural = "plnění doporučení"
        constraints = [
            models.UniqueConstraint(fields=["session", "report", "index"],
                                    name="uniq_recommendation_review"),
        ]
        ordering = ["report", "index"]

    def __str__(self):
        return f"{self.report.report_number} #{self.index}: {self.get_status_display()}"


class ReportStyle(OrgScopedModel):
    """
    Pokyny pro model (tón, struktura, délka), upravitelné v aplikaci: jedny pro text
    To hlavní, jedny pro návrh doporučení. Pevná pravidla (žádná vymyšlená čísla ani
    diagnózy) jsou v kódu a měnit nejdou.

    ``audience`` je prázdné – text je jeden pro všechny čtenáře. Vyplněné mají jen pokyny
    z doby, kdy měl každý čtenář svůj text; nepoužívají se, v nastavení jdou přečíst.
    """

    EVERYONE = ""

    class Kind(models.TextChoices):
        SUMMARY = "souhrn", "To hlavní"
        RECOMMENDATION = "doporuceni", "Návrh doporučení"

    audience = models.CharField("pro koho", max_length=10, choices=Audience.choices, blank=True,
                                default="")
    kind = models.CharField("k čemu", max_length=12, choices=Kind.choices,
                            default=Kind.SUMMARY)
    instructions = models.TextField("pokyny pro model")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="upravil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        verbose_name = "styl zprávy"
        verbose_name_plural = "styly zpráv"
        constraints = [
            models.UniqueConstraint(fields=["organization", "audience", "kind"],
                                    name="uniq_report_style_kind"),
        ]

    def __str__(self):
        return f"{self.get_audience_display() or 'všichni čtenáři'} – " \
               f"{self.get_kind_display().lower()}"


class ModelTrial(TimeStampedModel):
    """
    Zkušební text: jak by souhrn zprávy ze zkušební sady napsal jiný model
    nebo tentýž model s jinými pokyny. Do zprávy se nikdy nedostane.
    """

    report = models.ForeignKey(Report, verbose_name="zpráva", on_delete=models.CASCADE,
                               related_name="model_trials")
    model = models.CharField("model", max_length=120)
    audience = models.CharField("pro koho", max_length=10, choices=Audience.choices)
    text = models.TextField("text", blank=True)
    seconds = models.FloatField("trvání (s)", default=0)
    problems = models.JSONField("čísla bez opory v datech", default=list, blank=True)
    error = models.CharField("chyba", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="spustil",
                                   on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        verbose_name = "zkušební text modelu"
        verbose_name_plural = "zkušební texty modelů"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.report.report_number} – {self.model}"


class AiModel(TimeStampedModel):
    """
    Jazykový model, který aplikace nabízí – volí se v AI zprávách. Výchozí
    model píše nové zprávy; ostatní jdou zvolit u konkrétní zprávy.
    Bez záznamu platí LLM_MODEL a LLM_TIMEOUT z nastavení (.env).
    """

    name = models.CharField("název na serveru", max_length=120, unique=True,
                            help_text="Přesně jak ho uvádí LM Studio / Ollama, např. meta/muse-glimmer.")
    label = models.CharField("název v aplikaci", max_length=80, blank=True)
    timeout = models.PositiveIntegerField(
        "čekat nejvýš (s)", default=300,
        help_text="Velký model na počítači bez grafické karty potřebuje víc času.")
    is_default = models.BooleanField("výchozí", default=False)
    is_active = models.BooleanField("nabízet", default=True)

    class Meta:
        verbose_name = "jazykový model"
        verbose_name_plural = "jazykové modely"
        ordering = ["-is_default", "label", "name"]

    def __str__(self):
        return self.display

    @property
    def display(self) -> str:
        return self.label or self.name


# druhy zpráv se šablonou skladby (genetická zpráva má pevnou podobu ze schválených karet)
TEMPLATE_KIND_CHOICES = [
    (Report.Kind.TESTING, Report.Kind.TESTING.label),
    (Report.Kind.PERIOD, Report.Kind.PERIOD.label),
    ("tym", "Týmová zpráva pro trenéra"),
]


class SavedText(TimeStampedModel):
    """
    Uložený text: co si někdo napsal do zprávy a chce to použít i v dalších (saved_texts.py).
    Není u klienta – jeho jméno v něm být nesmí. Vložením se do zprávy opíše, pozdější změna
    uloženého textu už napsané zprávy nemění.
    """

    class Kind(models.TextChoices):
        TEXT = "text", "Vlastní text do zprávy"
        ADVICE = "rada", "Doporučení"
        GENETICS = "genetika", "Slovo z laboratoře v genetické zprávě"

    MAX_TEXT = 2000

    organization = models.ForeignKey("core.Organization", verbose_name="organizace",
                                     on_delete=models.CASCADE, related_name="saved_texts")
    kind = models.CharField("kam patří", max_length=10, choices=Kind.choices, default=Kind.TEXT)
    title = models.CharField("nadpis", max_length=200, blank=True)
    text = models.TextField("text", max_length=MAX_TEXT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="uložil",
                               on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="+")

    class Meta:
        verbose_name = "uložený text"
        verbose_name_plural = "uložené texty"
        ordering = ["kind", "title", "text"]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        """Jak se text pozná v nabídce: nadpis, bez něj začátek prvního řádku."""
        lines = [line.strip() for line in self.text.splitlines() if line.strip()]
        more = len(lines) - 1 if self.kind == self.Kind.ADVICE else 0
        short = self.shorten(self.title.strip() or (lines[0] if lines else ""))
        return f"{short} (+ {more})" if more > 0 else short

    @staticmethod
    def shorten(text: str, limit: int = 70) -> str:
        text = " ".join(text.split())
        return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


class ReportTemplate(TimeStampedModel):
    """
    Šablona skladby zprávy pro produkt, pro sport nebo zaměření (bez obou = obecná)
    a pro čtenáře. Koncept zprávy vznikne podle nejkonkrétnější šablony (produkt dne
    – u víc produktů první v pořadí, který šablonu má → sport → obecná → výchozí
    skladba); metodik pak skladbu u zprávy upraví. Změna šablony už vzniklé ani
    vydané zprávy nemění. Šablona nálezy ani doporučení z pravidel skrýt nesmí – to
    jde jen u konkrétní zprávy.
    """

    organization = models.ForeignKey("core.Organization", verbose_name="organizace",
                                     on_delete=models.CASCADE, related_name="report_templates")
    kind = models.CharField("druh zprávy", max_length=10, choices=TEMPLATE_KIND_CHOICES,
                            default=Report.Kind.TESTING)
    audience = models.CharField("pro koho", max_length=10, choices=Audience.choices)
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, null=True, blank=True,
                              related_name="report_templates",
                              help_text="Prázdné = obecná šablona pro všechny sporty.")
    product = models.ForeignKey("catalog.TestKind", verbose_name="produkt",
                                on_delete=models.CASCADE, null=True, blank=True,
                                related_name="report_templates",
                                help_text="Šablona zprávy z dne, kdy se měřil tento produkt.")
    composition = models.JSONField("skladba", default=list)
    note = models.CharField("poznámka", max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="upravil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    changed_by_name = models.CharField("upravil (jméno)", max_length=150, blank=True)

    class Meta:
        verbose_name = "šablona zprávy"
        verbose_name_plural = "šablony zpráv"
        ordering = ["kind", "sport__name", "audience"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "kind", "audience", "sport"],
                                    condition=models.Q(sport__isnull=False),
                                    name="uniq_report_template_sport"),
            models.UniqueConstraint(fields=["organization", "kind", "audience"],
                                    condition=models.Q(sport__isnull=True, product__isnull=True),
                                    name="uniq_report_template_general"),
            models.UniqueConstraint(fields=["organization", "kind", "audience", "product"],
                                    condition=models.Q(product__isnull=False),
                                    name="uniq_report_template_product"),
        ]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        if self.product_id:
            return f"produkt {self.product.name} – {AUDIENCE_FOR[self.audience]}"
        return f"{self.sport.name if self.sport_id else 'všechny sporty'} – {AUDIENCE_FOR[self.audience]}"



class TeamReport(OrgScopedModel):
    """
    Týmová zpráva pro trenéra: skupina (balíček pro sport) za období – jen
    klienti, kteří s tímto trenérem výsledky sdílejí. Skládá se z bloků jako
    ostatní zprávy (blocks.TEAM).

    Při vydání se zmrazí data (``snapshot``) s kódy klientů – pozdější oprava
    hodnot zprávu nezmění. Jména se doplní až při zobrazení podle toho, kdo
    zprávu čte: trenér vidí jména klientů, kteří s ním sdílejí, laboratoř
    podle svého oprávnění, jinak kódy. Když některý klient sdílení ukončí,
    trenér zprávu už neotevře.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Rozepsaná"
        RELEASED = "released", "Vydaná"
        WITHDRAWN = "withdrawn", "Stažená z oběhu"

    report_number = models.CharField("číslo zprávy", max_length=32, db_index=True)
    title = models.CharField("název", max_length=200, default="Týmová zpráva pro trenéra")
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.DRAFT)
    coach = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="trenér",
                              on_delete=models.PROTECT, related_name="team_reports")
    battery = models.ForeignKey("catalog.TestBattery", verbose_name="skupina (balíček pro sport)",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="team_reports")
    group_label = models.CharField("skupina", max_length=200, blank=True)
    period_from = models.DateField("období od")
    period_to = models.DateField("období do")
    subjects = models.ManyToManyField("subjects.Subject", verbose_name="klienti",
                                      related_name="team_reports", blank=True)
    composition = models.JSONField("skladba", null=True, blank=True)
    composition_source = models.CharField("skladba podle", max_length=200, blank=True)
    summary = models.TextField("souhrn", blank=True)
    summary_generated = models.TextField("souhrn, jak vznikl", blank=True)
    summary_edited = models.BooleanField("souhrn upraven", default=False)
    summary_skladba = models.CharField("skladba při psaní souhrnu", max_length=32, blank=True)
    llm_model = models.CharField("text sestavil", max_length=120, blank=True, default="šablona")
    generation_note = models.CharField("poznámka k textu", max_length=1000, blank=True)
    custom_note = models.TextField("komentář pro trenéra", blank=True)
    # Úpravy textů kliknutím ve zprávě a kroky zpět – stejně jako u zprávy klienta. Jména klientů
    # se v nich ukládají jako kódy a doplní se podle toho, kdo zprávu čte.
    adjustments = models.JSONField("úpravy ve zprávě", default=dict, blank=True)
    edit_steps = models.JSONField("kroky zpět", default=list, blank=True)
    disclaimer = models.TextField("doložka", default=DISCLAIMER)
    snapshot = models.JSONField("data při vydání", null=True, blank=True)
    released_at = models.DateTimeField("vydáno", null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="vydal",
                                    on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="released_team_reports")
    withdrawn_at = models.DateTimeField("staženo", null=True, blank=True)
    withdrawn_reason = models.CharField("důvod stažení", max_length=300, blank=True)
    opened_at = models.DateTimeField("poprvé otevřeno trenérem", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="založil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    # společné rozhraní se zprávou klienta (bloky, šablony bloků, úpravy ve zprávě)
    is_team = True
    is_period = False
    is_genetic = False
    session = None
    session_id = None
    supersedes = None
    version = 1
    rules_version = ""
    note_ai_model = ""
    input_fingerprint = ""
    show_name = False
    audience = "trener"

    class Meta:
        verbose_name = "týmová zpráva"
        verbose_name_plural = "týmové zprávy"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.report_number} – {self.group_label}"

    @property
    def edits(self) -> dict:
        from . import adjust

        return adjust.for_reader(self.adjustments, self.audience)

    common_edits = edits

    @property
    def is_editable(self) -> bool:
        return self.status == self.Status.DRAFT

    @property
    def is_released(self) -> bool:
        return self.status == self.Status.RELEASED

    @property
    def is_withdrawn(self) -> bool:
        return self.status == self.Status.WITHDRAWN

    @property
    def is_writing(self) -> bool:
        return False

    @property
    def audience_for(self) -> str:
        return AUDIENCE_FOR.get(self.audience, "")

    @property
    def period_text(self) -> str:
        return period_text(self.period_from, self.period_to)
