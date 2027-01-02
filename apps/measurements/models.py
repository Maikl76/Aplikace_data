"""
Měření: testovací den -> protokol -> pokusy -> jednotlivé hodnoty.

Dvě rozhodnutí, která tvarují celý model:

1. Ukládají se POKUSY, ne průměry. Tři výskoky na force plate nesou jinou
   informaci než jejich průměr – variabilita mezi pokusy je sama o sobě
   ukazatel. Jakmile uložíte jen průměr, zpátky se nedostanete.

2. Kvalifikátory (strana, režim, rychlost, segment) jsou POLE, ne součást
   názvu metriky. Původní "Vnitrni rotace koncentricka (210°/s)" mělo
   v jednom řetězci schované čtyři nezávislé osy. Takhle jde asymetrii
   počítat obecně pro force plate, izokinetiku i sílu úchopu najednou.
"""

from django.conf import settings
from django.db import models

from apps.core.models import OrgScopedModel, TimeStampedModel


class Side(models.TextChoices):
    LEFT = "L", "Levá"
    RIGHT = "R", "Pravá"
    BILATERAL = "B", "Oboustranně"
    DOMINANT = "D", "Dominantní"
    NONDOMINANT = "N", "Nedominantní"


def canonical_side(side: str) -> str:
    """Oboustranná hodnota bývá uložená jako „B“ i bez strany – pro klíče je to totéž."""
    return Side.BILATERAL if side in ("", Side.BILATERAL) else side


def real_side(side: str, dominant: str = "") -> str:
    """Dominantní/nedominantní strana jako levá/pravá, když u klienta víme, která to je."""
    side = canonical_side(side)
    if side in (Side.DOMINANT, Side.NONDOMINANT) and dominant in (Side.LEFT, Side.RIGHT):
        other = Side.LEFT if dominant == Side.RIGHT else Side.RIGHT
        return dominant if side == Side.DOMINANT else other
    return side


class Mode(models.TextChoices):
    CONCENTRIC = "con", "Koncentricky"
    ECCENTRIC = "ecc", "Excentricky"
    ISOMETRIC = "iso", "Izometricky"
    NA = "", "Neurčeno"


class TestSession(OrgScopedModel):
    """Jedna návštěva laboratoře. Kontext je součást dat, ne poznámka."""

    class SeasonPhase(models.TextChoices):
        PREPARATION = "prep", "Přípravné období"
        COMPETITION = "comp", "Závodní období"
        TRANSITION = "trans", "Přechodné období"
        RETURN = "rtp", "Návrat po zranění"
        UNKNOWN = "", "Neuvedeno"

    subject = models.ForeignKey("subjects.Subject", verbose_name="klient",
                                on_delete=models.PROTECT, related_name="sessions")
    date = models.DateField("datum", db_index=True)
    location = models.CharField("místo", max_length=120, blank=True)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="operátor",
                                 on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="sessions")
    season_phase = models.CharField("fáze sezóny", max_length=10,
                                    choices=SeasonPhase.choices, blank=True)
    fatigue_rating = models.PositiveSmallIntegerField("subjektivní únava (1–10)",
                                                      null=True, blank=True)
    # Prostředí – u terénních testů a Wingate ovlivňuje výkon.
    temperature_c = models.FloatField("teplota (°C)", null=True, blank=True)
    humidity_pct = models.FloatField("vlhkost (%)", null=True, blank=True)
    note = models.TextField("poznámka", blank=True)
    # Podle kterého balíčku pro sport byl den založen (Individuální i Týmové testování).
    # Řídí pořadí testů při zadávání a v režimu u přístroje; prázdné = balíček
    # sportu a kategorie klienta.
    battery = models.ForeignKey("catalog.TestBattery", verbose_name="balíček pro sport",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="sessions")
    # Které produkty se v den měřily (Co budete měřit? – apps/measurements/selection.py).
    # Podle nich vzniká zpráva: co klient absolvoval a co dostává, kapitola za produkt.
    products = models.ManyToManyField("catalog.TestKind", verbose_name="produkty", blank=True,
                                      related_name="sessions")
    # Koncept zprávy k tomuto dni někdo smazal ručně: sám už nevznikne
    # (jinak by se po dalším uložení hodnoty nebo importu založil znovu).
    # Ručně ho založit jde dál.
    draft_deleted = models.BooleanField("koncept zprávy smazán ručně", default=False)

    class Meta:
        verbose_name = "testovací den"
        verbose_name_plural = "testovací dny"
        ordering = ["-date"]
        indexes = [models.Index(fields=["subject", "-date"])]
        # Jeden klient má v jeden den jeden testovací den. Druhý by rozdělil
        # měření do dvou zpráv a shodil zakládání dne ze skupiny.
        constraints = [
            models.UniqueConstraint(
                fields=["subject", "date"], name="uniq_session_per_day",
                violation_error_message="Tento klient už má v ten den testovací den – "
                                        "testy přidejte do něj."),
        ]

    def __str__(self):
        return f"{self.subject.code} – {self.date:%d.%m.%Y}"


class ProtocolRun(TimeStampedModel):
    """Provedení jednoho protokolu v rámci testovacího dne."""

    session = models.ForeignKey(TestSession, verbose_name="testovací den",
                                on_delete=models.CASCADE, related_name="protocol_runs")
    protocol = models.ForeignKey("catalog.Protocol", verbose_name="protokol",
                                 on_delete=models.PROTECT, related_name="runs")
    conditions = models.JSONField("podmínky", default=dict, blank=True,
                                  help_text='Např. {"teplota": 21, "rozcvicka_min": 10}')
    note = models.TextField("poznámka", blank=True)

    # Kdy přesně test proběhl. Většinou se protokol měří jednou za den,
    # ale jde i opakovaně (před zátěží / po zátěži) – pak má každé
    # provedení vlastní čas a jen jedno je „hlavní“ hodnotou dne.
    started_at = models.DateTimeField("čas testu", null=True, blank=True)
    is_primary = models.BooleanField(
        "hlavní měření dne", default=True,
        help_text="Z hlavního provedení se berou hodnoty dne do trendů, pravidel "
                  "a srovnání. Opakovaná měření téhož dne se ukazují zvlášť.")
    external_ref = models.CharField(
        "identifikace ve zdroji", max_length=200, blank=True, db_index=True,
        help_text="Např. ID testu z VALD. Díky ní opakovaný import téhož testu "
                  "nic nezdvojí, jen aktualizuje hodnoty.")

    class Meta:
        verbose_name = "provedení protokolu"
        verbose_name_plural = "provedení protokolů"
        ordering = ["started_at", "created_at"]

    def __str__(self):
        return f"{self.session} / {self.protocol.code}"


class Trial(models.Model):
    """
    Jeden pokus. Neplatný pokus se NEMAŽE – označí se a zůstane v datech
    i s důvodem, aby šlo zpětně doložit, proč se s ním nepočítalo.
    """

    protocol_run = models.ForeignKey(ProtocolRun, verbose_name="provedení protokolu",
                                     on_delete=models.CASCADE, related_name="trials")
    number = models.PositiveSmallIntegerField("pořadí pokusu")
    is_valid = models.BooleanField("platný", default=True)
    invalid_reason = models.CharField("důvod neplatnosti", max_length=255, blank=True)

    class Meta:
        verbose_name = "pokus"
        verbose_name_plural = "pokusy"
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["protocol_run", "number"], name="uniq_trial_number"),
        ]

    def __str__(self):
        return f"{self.protocol_run} – pokus {self.number}"


class MeasurementQuerySet(models.QuerySet):
    """
    Čtení naměřených hodnot. Výsledky, přehledy, srovnání, vlastní data i zprávy čtou jen
    ``counted()`` – jinak by se do nich dostalo číslo, které nikdo neověřil.
    """

    def counted(self):
        """Hodnoty, se kterými se počítá: platný pokus a číslo obvyklé, nebo potvrzené."""
        return self.filter(trial__is_valid=True).exclude(quality__in=Measurement.NOT_COUNTED)

    def unusual(self):
        """
        Čísla mimo obvyklé rozmezí, která čekají, až je někdo potvrdí nebo vyřadí. V neplatném
        pokusu se na ně není proč ptát – ten se nepočítá celý.
        """
        return self.filter(trial__is_valid=True, quality__in=Measurement.WAITING)


class Measurement(models.Model):
    """
    Jedna naměřená hodnota. Kvalifikátory rozlišují, čeho se týká –
    proto stačí jedna definice metriky pro obě strany i všechny rychlosti.
    """

    class Quality(models.TextChoices):
        OK = "ok", "V pořádku"
        OUT_OF_RANGE = "range", "Neobvyklá, čeká na ověření"
        SUSPECT = "suspect", "Podezřelá, čeká na ověření"
        CONFIRMED = "confirmed", "Neobvyklá, ověřená"
        EXCLUDED = "excluded", "Nepočítá se"
        MANUAL = "manual", "Ručně upraveno"

    # Neobvyklé číslo se nepočítá, dokud ho někdo nepotvrdí (apps/measurements/unusual.py).
    WAITING = (Quality.OUT_OF_RANGE, Quality.SUSPECT)
    NOT_COUNTED = (*WAITING, Quality.EXCLUDED)

    trial = models.ForeignKey(Trial, verbose_name="pokus", on_delete=models.CASCADE,
                              related_name="measurements")
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="metrika",
                               on_delete=models.PROTECT, related_name="measurements")

    side = models.CharField("strana", max_length=1, choices=Side.choices, blank=True)
    mode = models.CharField("režim", max_length=3, choices=Mode.choices, blank=True)
    speed = models.FloatField("rychlost (°/s)", null=True, blank=True)
    segment = models.CharField("segment", max_length=32, blank=True,
                               help_text="Např. paže, trup, noha – u segmentálních metod.")

    value = models.FloatField("hodnota")
    quality = models.CharField("kvalita", max_length=10, choices=Quality.choices,
                               default=Quality.OK)
    note = models.CharField("poznámka", max_length=255, blank=True)

    objects = MeasurementQuerySet.as_manager()

    class Meta:
        verbose_name = "měření"
        verbose_name_plural = "měření"
        indexes = [
            models.Index(fields=["metric", "side", "mode", "speed"]),
            models.Index(fields=["trial", "metric"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["trial", "metric", "side", "mode", "speed", "segment"],
                name="uniq_measurement_qualifiers",
            ),
        ]

    def __str__(self):
        bits = [self.metric.code]
        if self.side:
            bits.append(self.get_side_display())
        if self.mode:
            bits.append(self.get_mode_display())
        if self.speed:
            bits.append(f"{self.speed:g}°/s")
        return f"{' '.join(bits)} = {self.value:g}"

    @property
    def qualifier_key(self) -> tuple:
        """Klíč pro párování hodnot napříč měřeními (levá vs pravá, v čase)."""
        return (self.metric_id, self.mode, self.speed, self.segment)


class Stage(models.Model):
    """
    Jeden stupeň stupňovaného zátěžového testu: zatížení (výkon ve W, nebo rychlost v km/h
    podle nastavení zón testu), tep, laktát a okysličení svalu (SmO2, Moxy). Z laktátu se
    počítají laktátové prahy (apps/analytics/zones.py) a ukládají se jako běžné ukazatele
    (Výkon na LT2…), takže na ně platí normy, MDC, vývoj v čase i pravidla.
    """

    protocol_run = models.ForeignKey(ProtocolRun, verbose_name="provedení protokolu",
                                     on_delete=models.CASCADE, related_name="stages")
    number = models.PositiveSmallIntegerField("pořadí stupně")
    load = models.FloatField("zatížení")
    heart_rate = models.FloatField("tep (tepy/min)", null=True, blank=True)
    lactate = models.FloatField("laktát (mmol/l)", null=True, blank=True)
    smo2 = models.FloatField("okysličení svalu SmO2 (%)", null=True, blank=True)

    class Meta:
        verbose_name = "stupeň testu"
        verbose_name_plural = "stupně testu"
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["protocol_run", "number"], name="uniq_stage_number"),
        ]

    def __str__(self):
        return f"{self.protocol_run} – stupeň {self.number}"


class RawFile(TimeStampedModel):
    """
    Originální export z přístroje. Nikdy se nepřepisuje ani nemaže –
    za dva roky můžete chtít přepočítat metriku, kterou dnes neznáte.
    Velké časové řady (křivka síla-čas, breath-by-breath) jdou jako
    parquet do objektového úložiště, v databázi zůstává jen ukazatel.
    """

    protocol_run = models.ForeignKey(ProtocolRun, verbose_name="provedení protokolu",
                                     on_delete=models.CASCADE, related_name="raw_files",
                                     null=True, blank=True)
    file = models.FileField("soubor", upload_to="raw/%Y/%m/")
    original_name = models.CharField("původní název", max_length=255)
    content_hash = models.CharField("otisk obsahu (SHA-256)", max_length=64, db_index=True,
                                    help_text="Zabrání dvojímu importu téhož souboru.")
    device = models.CharField("přístroj", max_length=120, blank=True)
    format = models.CharField("formát", max_length=40, blank=True)
    size_bytes = models.BigIntegerField("velikost", default=0)

    class Meta:
        verbose_name = "zdrojový soubor"
        verbose_name_plural = "zdrojové soubory"
        ordering = ["-created_at"]

    def __str__(self):
        return self.original_name


class QuestionnaireResponse(TimeStampedModel):
    """
    Vyplněný dotazník. Buď k testovacímu dni (RPE, případně po konkrétním
    testu), nebo samostatně ke klientovi (dotazník ke genetickému vyšetření).
    Vyplnit ho může operátor, nebo klient sám (QR kód, portál).
    """

    class Source(models.TextChoices):
        OPERATOR = "operator", "Zadal operátor"
        SUBJECT = "sportovec", "Vyplnil klient"

    subject = models.ForeignKey("subjects.Subject", verbose_name="klient",
                                on_delete=models.CASCADE, related_name="questionnaire_responses")
    session = models.ForeignKey(TestSession, verbose_name="testovací den",
                                on_delete=models.CASCADE, related_name="responses",
                                null=True, blank=True)
    protocol_run = models.ForeignKey(ProtocolRun, verbose_name="po testu",
                                     on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="responses")
    questionnaire = models.ForeignKey("catalog.Questionnaire", verbose_name="dotazník",
                                      on_delete=models.PROTECT, related_name="responses")
    source = models.CharField("kdo vyplnil", max_length=10, choices=Source.choices,
                              default=Source.OPERATOR)

    class Meta:
        verbose_name = "vyplněný dotazník"
        verbose_name_plural = "vyplněné dotazníky"
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.session or self.subject} / {self.questionnaire.code}"

    def answers_by_code(self) -> dict:
        return {a.question.code: a for a in self.answers.select_related("question")}


class Answer(models.Model):
    """
    Odpověď na otázku. Stav „nevím“ a „netýká se“ je plnohodnotná odpověď
    bez hodnoty – ve zprávě se nikdy nepřekládá na „ne“.
    """

    class State(models.TextChoices):
        ANSWERED = "answered", "Odpovězeno"
        UNKNOWN = "unknown", "Nevím"
        NA = "na", "Netýká se"
        MISSING = "missing", "Bez odpovědi"

    response = models.ForeignKey(QuestionnaireResponse, verbose_name="vyplněný dotazník",
                                 on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey("catalog.Question", verbose_name="otázka",
                                 on_delete=models.PROTECT, related_name="answers")
    value = models.FloatField("hodnota", null=True, blank=True)
    text = models.TextField("text", blank=True)
    choices = models.JSONField("zvolené možnosti", default=list, blank=True)
    state = models.CharField("stav", max_length=8, choices=State.choices,
                             default=State.ANSWERED)

    class Meta:
        verbose_name = "odpověď"
        verbose_name_plural = "odpovědi"
        constraints = [
            models.UniqueConstraint(fields=["response", "question"], name="uniq_answer"),
        ]

    def __str__(self):
        return f"{self.question.code} = {self.display()}"

    @property
    def is_answered(self) -> bool:
        return self.state == self.State.ANSWERED

    def display(self) -> str:
        """Odpověď slovy – pro obrazovku i zprávu."""
        if not self.is_answered:
            return self.get_state_display().lower()
        question = self.question
        kind = question.kind
        Kind = type(question).Kind
        if kind == Kind.SCALE:
            if self.value is None:
                return ""
            label = question.label(self.value)
            return f"{self.value:g}".replace(".", ",") + (f" – {label}" if label else "")
        if kind == Kind.NUMBER:
            if self.value is None:
                return ""
            return (f"{self.value:g}".replace(".", ",")
                    + (f" {question.unit}" if question.unit else ""))
        if kind == Kind.YESNO:
            return "" if self.value is None else ("ano" if self.value else "ne")
        if kind in (Kind.CHOICE, Kind.MULTI):
            return ", ".join(question.option_label(c) for c in (self.choices or []))
        return self.text
