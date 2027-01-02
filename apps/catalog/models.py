"""
Katalog: protokoly, metriky, normy.

Tohle je vrstva, která v původní aplikaci chyběla – byla zadrátovaná
v kódu (``GRAPH_GROUPS``, ``variable_legends``, ``desired_direction``
v analyza.py). Přidat nový test tam znamenalo editovat tři slovníky
a nasadit novou verzi. Tady je to záznam v databázi, který založíte
v administraci.

Záznamy s ``organization = NULL`` jsou sdílené napříč pracovišti.
"""

import re
import uuid

from django.conf import settings
from django.db import models

from apps.core.models import Organization, OrgScopedModel, TimeStampedModel
from apps.measurements.models import Mode, Side, real_side
from apps.subjects.models import Subject


class TestFamily(models.TextChoices):
    """
    Výchozí produkty (dříve „druhy testů“) – kódy, se kterými počítá výchozí
    katalog. Seznam produktů je v databázi (``TestKind``): metodici zakládají
    další, přejmenovávají a řadí.
    """

    FORCE_PLATE = "force_plate", "Force plate"
    DYNAMOMETRY = "dynamometry", "Dynamometrie"
    SPIROERGOMETRY = "spiro", "Spiroergometrie"
    BODY_COMPOSITION = "body_comp", "Složení těla"
    FIELD = "field", "Terénní test"
    OTHER = "other", "Jiné"


class TestKind(TimeStampedModel):
    """
    Produkt (dříve „druh testu“): diagnostika, kterou laboratoř klientovi
    nabízí – co klient absolvuje, co dostane a které testy (s ukazateli) se
    měří. Je i oblastí odpovědnosti: metodik nastavuje testy, ukazatele, MDC
    a popisy jen u produktů, za které odpovídá (``Access.families`` = kódy
    produktů). Nový produkt založí kterýkoli metodik a rovnou za něj odpovídá.
    Kód se po založení nemění, takže přejmenování nerozbije přístupy ani katalog.

    Testy jsou samostatné (Metodika testování → Další nastavení → Testy); produkt je jen výběr
    testů (``protocols``) a jeden test může být v kolika produktech je potřeba.
    Přidání ani odebrání testu z produktu test nemění. Test nastavuje správce
    a metodik, který odpovídá za některý produkt, ve kterém test je
    (``access.test_allowed``). Produkt může být volitelným modulem jiného
    (``parent``) – například laktát k zátěžovému testu. Ceny ani DPH tu nejsou:
    jde jen o diagnostiku a zprávu z ní.
    """

    code = models.SlugField("kód", max_length=20, unique=True)
    name = models.CharField("název", max_length=80)
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    description = models.TextField(
        "co klient absolvuje", blank=True,
        help_text="Jednou dvěma větami: co klient v laboratoři dělá. Zpráva tím začíná.")
    output = models.TextField(
        "co klient dostane", blank=True,
        help_text="Výstup pro klienta – výsledky, tréninkové zóny, doporučení…")
    parent = models.ForeignKey(
        "self", verbose_name="volitelný modul k produktu", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="modules",
        help_text="Prázdné = samostatný produkt. Modul se měří jen spolu s produktem, "
                  "ke kterému patří (laktát k zátěžovému testu).")
    protocols = models.ManyToManyField(
        "Protocol", verbose_name="testy", blank=True, related_name="products",
        help_text="Testy, které se v produktu měří. Testy jsou samostatné – jeden test "
                  "může být ve více produktech; odebráním z produktu se test nemění.")

    class Meta:
        verbose_name = "produkt"
        verbose_name_plural = "produkty"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    def tests(self, *, active_only: bool = True):
        """Testy v produktu podle názvu (bez vypnutých, když ``active_only``)."""
        found = self.protocols.all()
        if active_only:
            found = found.filter(is_active=True)
        return found.order_by("name", "-version")

    @classmethod
    def choices(cls) -> list[tuple[str, str]]:
        return list(cls.objects.values_list("code", "name"))

    @classmethod
    def measured(cls, *, also=()):
        """Produkty, které mají co měřit – jen na ty může klient přijít (``also`` = i tyhle)."""
        ready = cls.protocols.through.objects.filter(protocol__is_active=True)
        return cls.objects.filter(models.Q(pk__in=ready.values("testkind"))
                                  | models.Q(pk__in=[kind.pk for kind in also]))

    @classmethod
    def labels(cls) -> dict[str, str]:
        return dict(cls.objects.values_list("code", "name"))

    @classmethod
    def default_code(cls, preferred: str = TestFamily.FIELD) -> str:
        """Produkt pro nový test (nebo neznámou hodnotu): preferovaný, jinak první v pořadí."""
        codes = list(cls.objects.values_list("code", flat=True))
        if preferred in codes:
            return preferred
        return codes[0] if codes else preferred


def kind_label(code: str, labels: dict | None = None) -> str:
    """Název produktu podle kódu (neznámý kód se ukáže, jak je)."""
    if labels is None:
        labels = TestKind.labels()
    return labels.get(code, code)


class CatalogModel(TimeStampedModel):
    """Katalogový záznam: buď sdílený (organization=NULL), nebo vlastní."""

    organization = models.ForeignKey(
        Organization, verbose_name="organizace", on_delete=models.CASCADE,
        null=True, blank=True, related_name="%(class)s_set",
        help_text="Prázdné = sdílený záznam platný pro všechna pracoviště.",
    )

    class Meta:
        abstract = True

    @property
    def is_shared(self) -> bool:
        return self.organization_id is None


class Protocol(CatalogModel):
    """
    Konkrétní testovací procedura, např. "CMJ na force plate" nebo
    "izokinetika ramene 210°/s". Verzovaná – změna procedury znamená
    novou verzi, ne přepis té staré, aby zůstala srovnatelnost.
    """

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=200)
    family = models.CharField("výchozí produkt", max_length=20,
                              help_text="Kód produktu (TestKind), kde test vznikl – metodika "
                                        "v Souvislostech mezi metodikami. Ve kterých produktech "
                                        "test je, určují produkty (TestKind.protocols).")
    version = models.PositiveSmallIntegerField("verze", default=1)
    description = models.TextField("popis procedury", blank=True)
    device = models.CharField("přístroj", max_length=120, blank=True)
    default_trials = models.PositiveSmallIntegerField("počet pokusů", default=3,
                                                      help_text="Kolik opakování se standardně "
                                                                "měří. Zadávací formulář podle "
                                                                "toho udělá sloupce.")
    rest_seconds = models.PositiveSmallIntegerField(
        "pauza mezi pokusy (s)", null=True, blank=True,
        help_text="Při zadávání se nabídne odpočet pauzy. Prázdné = bez odpočtu.")
    athlete_text = models.TextField(
        "jak test probíhá – pro klienta", blank=True,
        help_text="Jedna až dvě věty laicky: co klient dělá a co test měří. Ukazuje se v portálu.")
    rpe_after = models.BooleanField(
        "po testu zaznamenat RPE", default=False,
        help_text="Při zadávání se nabídne škála RPE (subjektivně vnímané úsilí). "
                  "Hodí se u zátěžových testů – Wingate, spiroergometrie, terénní běhy.")
    # Stupňovaný zátěžový test s tréninkovými zónami (apps/analytics/zones.py): zatížení
    # (výkon / rychlost), z jakých prahů jsou zóny, metody laktátových prahů a tabulka zón.
    # Prázdné = test zóny nepočítá. Nastavuje metodik u testu (Metodika testování → Další nastavení → Testy).
    zones = models.JSONField(
        "tréninkové zóny", null=True, blank=True,
        help_text="Nastavení zón a prahů stupňovaného testu; prázdné = test zóny nepočítá.")
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "protokol"
        verbose_name_plural = "protokoly"
        ordering = ["family", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code", "version"],
                                    name="uniq_protocol_code_version"),
        ]

    def __str__(self):
        return f"{self.name} (v{self.version})"

    def save(self, *args, **kwargs):
        """
        Nový test začíná ve svém výchozím produktu (``family``), pokud takový produkt je –
        startovní katalog, přenos i formulář testu. Další produkty se přidávají
        a odebírají na stránce produktu nebo zaškrtnutím v úpravě testu.
        """
        created = self._state.adding
        super().save(*args, **kwargs)
        if created:
            kind = TestKind.objects.filter(code=self.family).first()
            if kind is not None:
                kind.protocols.add(self)

    @property
    def family_label(self) -> str:
        return kind_label(self.family)


class Direction(models.TextChoices):
    """Co je u metriky žádoucí. Nahrazuje slovník desired_direction."""

    HIGHER = "higher", "Vyšší je lepší"
    LOWER = "lower", "Nižší je lepší"
    OPTIMAL = "optimal", "Optimum v pásmu"
    NEUTRAL = "neutral", "Neutrální (jen sledovaná)"


class BodyRegion(models.TextChoices):
    """
    Oblast těla na postavě (karta klienta, zpráva, portál trenéra). Strana se bere
    z měření (levá, pravá, oboustranně); prázdná oblast = celkový ukazatel (VO2max,
    sprint, výška výskoku…), který na postavu nepatří.
    """

    HEAD = "hlava", "hlava a krk"
    SHOULDER = "rameno", "rameno"
    ARM = "paze", "paže (celá)"
    FOREARM = "predlokti", "předloktí a ruka"
    TRUNK = "trup", "trup"
    BACK = "zada", "záda a páteř"
    HIP = "kycel", "kyčel"
    LEG = "noha", "dolní končetina (celá)"
    THIGH = "stehno", "stehno"
    KNEE = "koleno", "koleno"
    SHANK = "lytko", "bérec a lýtko"
    ANKLE = "kotnik", "kotník a chodidlo"


class MetricDef(CatalogModel):
    """
    Definice metriky. Kvalifikátory (strana, režim, rychlost, segment)
    se NEPÍŠÍ do názvu – jsou to pole na Measurement. Proto tu je jedna
    "Vnitřní rotace koncentricky" a ne čtyři varianty podle rychlosti
    a strany. Díky tomu jde asymetrii počítat obecně, jedním pravidlem
    pro všechny testy.
    """

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=200)
    family = models.CharField("výchozí produkt", max_length=20,
                              help_text="Kód produktu (TestKind), kde ukazatel vznikl – metodika "
                                        "v Souvislostech mezi metodikami. Ukazatel nastavuje "
                                        "metodik produktu, ve kterém je test, který ho měří.")
    unit = models.CharField("jednotka", max_length=32, blank=True)
    direction = models.CharField("žádoucí směr", max_length=10, choices=Direction.choices,
                                 default=Direction.HIGHER)
    description = models.TextField("popis", blank=True,
                                   help_text="Text do legendy zprávy.")
    # Co ukazatel znamená pro laika – do portálu a do vysvětlivek zprávy.
    # Jedna věta pro klienta, jedna pro trenéra; model je může navrhnout,
    # laboratoř schválí (otázka Co to číslo znamená? u výsledku).
    athlete_text = models.TextField("co to znamená – pro klienta", blank=True)
    coach_text = models.TextField("co to znamená – pro trenéra", blank=True)

    # Čtyři otázky u výsledku (apps.catalog.answers, docs/metodika.md): co číslo znamená, je to
    # hodně nebo málo, je změna skutečná, kdy upozornit. Normy, MDC a pravidla mají vlastní
    # záznamy; tady je jen to, co jinde zapsat nejde.
    own_data = models.BooleanField(
        "srovnávat s našimi klienty", null=True, blank=True,
        help_text="Ve zprávě pásmo z vlastních měření. Prázdné = podle nastavení pracoviště "
                  "(metodik se ještě nerozhodl).")
    no_alert = models.BooleanField(
        "bez upozornění", default=False,
        help_text="Metodik rozhodl, že u výsledku zpráva na žádnou hranici neupozorňuje.")

    # Rozlišení skutečné změny od šumu měření. Bez těchto dvou čísel
    # nelze u opakovaného měření říct, jestli "o 2,31 vyšší" něco znamená.
    typical_error = models.FloatField("typická chyba měření", null=True, blank=True)
    mdc = models.FloatField("MDC", null=True, blank=True,
                            help_text="Nejmenší detekovatelná změna (v jednotkách metriky).")
    mdc_source = models.CharField(
        "zdroj MDC", max_length=300, blank=True,
        help_text="Odkud hodnota je: citace, nebo vlastní reliability studie (kdy, kolik osob).")
    swc = models.FloatField("SWC", null=True, blank=True,
                            help_text="Nejmenší prakticky významná změna.")

    # Meze pro validaci importu – hodnota mimo rozsah se označí, neuloží mlčky.
    plausible_min = models.FloatField("věrohodné minimum", null=True, blank=True)
    plausible_max = models.FloatField("věrohodné maximum", null=True, blank=True)

    decimals = models.PositiveSmallIntegerField("desetinná místa", default=2)

    class OdsRole(models.TextChoices):
        OUTCOME = "vysledek", "Výsledek (co klient dokázal)"
        DRIVER = "pricina", "Příčina (co výsledek pohání)"
        STRATEGY = "strategie", "Strategie (jak pohyb provedl)"

    # Rozdělení metrik podle ODS (Outcome – Driver – Strategy). Zpráva pak
    # umí říct, proč se výsledek změnil: silou, nebo jiným provedením skoku.
    ods_role = models.CharField("role v ODS", max_length=10, choices=OdsRole.choices,
                                blank=True)
    trial_cv_limit = models.FloatField(
        "max. rozptyl pokusů (CV %)", null=True, blank=True,
        help_text="Když se pokusy téhož dne liší víc (variační koeficient), aplikace "
                  "upozorní, že je vhodné pokus zopakovat. Prázdné = nekontroluje se.")
    class TrialRule(models.TextChoices):
        MEAN = "prumer", "Průměr platných pokusů"
        BEST = "nejlepsi", "Nejlepší pokus"
        LAST = "posledni", "Poslední pokus"

    # Jak z pokusů vznikne hodnota dne. U výskoků se obvykle průměruje,
    # u sprintu nebo síly stisku se bere nejlepší pokus.
    trial_rule = models.CharField(
        "hodnota dne z pokusů", max_length=10, choices=TrialRule.choices,
        default=TrialRule.MEAN,
        help_text="Nejlepší = nejvyšší, nebo nejnižší hodnota podle žádoucího směru "
                  "(u času sprintu nejkratší). U ukazatelů bez směru se průměruje.")
    loinc_code = models.CharField("kód LOINC", max_length=20, blank=True,
                                  help_text="Jen tam, kde standard existuje (složení těla, laboratoř).")
    body_region = models.CharField(
        "oblast těla", max_length=12, choices=BodyRegion.choices, blank=True,
        help_text="Kde se ukazatel ukáže na postavě; strana se bere z měření. Prázdné = celkový "
                  "ukazatel (VO2max, sprint…), na postavu nepatří. U segmentů složení těla "
                  "rozhoduje segment (paže, noha, trup).")
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "metrika"
        verbose_name_plural = "metriky"
        ordering = ["family", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uniq_metric_code_per_org"),
        ]

    def __str__(self):
        return f"{self.name} [{self.unit}]" if self.unit else self.name

    @property
    def family_label(self) -> str:
        return kind_label(self.family)

    def day_value(self, values: list[float]) -> float:
        """Hodnota dne z pokusů (seřazených podle pořadí) podle pravidla metriky."""
        if not values:
            raise ValueError("žádné pokusy")
        if self.trial_rule == self.TrialRule.LAST:
            return values[-1]
        if self.trial_rule == self.TrialRule.BEST:
            if self.direction == Direction.HIGHER:
                return max(values)
            if self.direction == Direction.LOWER:
                return min(values)
        return sum(values) / len(values)

    @property
    def trial_rule_note(self) -> str:
        """Krátká poznámka do tabulek, když se nepočítá průměr."""
        if self.trial_rule == self.TrialRule.LAST:
            return "poslední pokus"
        if self.trial_rule == self.TrialRule.BEST and self.direction in (Direction.HIGHER,
                                                                          Direction.LOWER):
            return "nejlepší pokus"
        return ""

    def is_plausible(self, value: float) -> bool:
        if self.plausible_min is not None and value < self.plausible_min:
            return False
        if self.plausible_max is not None and value > self.plausible_max:
            return False
        return True

    def change_is_real(self, delta: float) -> bool:
        """Přesahuje změna chybu měření? Bez MDC nelze rozhodnout."""
        if self.mdc is None:
            return False
        return abs(delta) >= self.mdc

    def change_is_worthwhile(self, delta: float) -> bool:
        if self.swc is None:
            return False
        return abs(delta) >= self.swc


class ProtocolMetric(models.Model):
    """Které metriky daný protokol produkuje a v jakém pořadí."""

    protocol = models.ForeignKey(Protocol, verbose_name="protokol", on_delete=models.CASCADE,
                                 related_name="protocol_metrics")
    metric = models.ForeignKey(MetricDef, verbose_name="metrika", on_delete=models.PROTECT,
                               related_name="protocol_metrics")
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    is_primary = models.BooleanField("klíčová metrika", default=False,
                                     help_text="Zobrazuje se na kartě klienta a v souhrnu zprávy.")
    is_optional = models.BooleanField(
        "volitelný ukazatel", default=False,
        help_text="Nepočítá se do vyplněnosti testu – test je hotový i bez něj "
                  "(např. výška, kterou přístroj neexportuje).")

    # Které kombinace kvalifikátorů se u téhle metriky v tomhle protokolu
    # měří. Díky tomu je zadávací formulář daný daty: nový protokol se
    # založí v administraci a obrazovka pro něj vznikne sama.
    sides = models.JSONField("strany", default=list, blank=True,
                             help_text='Např. ["L", "R"] nebo ["B"]. Prázdné = bez rozlišení.')
    modes = models.JSONField("režimy", default=list, blank=True,
                             help_text='Např. ["con", "ecc"]. Prázdné = bez rozlišení.')
    speeds = models.JSONField("rychlosti", default=list, blank=True,
                              help_text="Např. [210, 300]. Prázdné = bez rozlišení.")
    segments = models.JSONField("segmenty", default=list, blank=True,
                                help_text='Např. ["paze", "noha", "trup"].')

    class Meta:
        verbose_name = "metrika protokolu"
        verbose_name_plural = "metriky protokolu"
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(fields=["protocol", "metric"], name="uniq_protocol_metric"),
        ]

    def __str__(self):
        return f"{self.protocol.code} / {self.metric.code}"

    def qualifier_combinations(self) -> list[dict]:
        """
        Kartézský součin kvalifikátorů – jeden prvek = jeden řádek
        zadávacího formuláře. Prázdný seznam znamená "bez rozlišení",
        proto se nahrazuje [""] / [None].
        """
        sides = self.sides or [""]
        modes = self.modes or [""]
        speeds = self.speeds or [None]
        segments = self.segments or [""]

        return [
            {"side": side, "mode": mode, "speed": speed, "segment": segment}
            for segment in segments
            for side in sides
            for mode in modes
            for speed in speeds
        ]


AGE_TEXT = "{} let"


class ReviewStatus(models.TextChoices):
    """Stav hodnoty pro skupinu (normy, MDC a SWC): platí jen jedna pro skupinu."""

    PROPOSED = "navrh", "návrh"
    ACTIVE = "platna", "platná"
    REPLACED = "nahrazena", "nahrazená"
    RETIRED = "vyrazena", "vyřazená"
    REJECTED = "odmitnuta", "odmítnutý návrh"


class GroupScope:
    """
    Pro koho záznam platí – společná kritéria norem a MDC/SWC skupin: sport či
    zaměření, pohlaví, věk, úroveň, strana, režim, rychlost a test (přístroj).
    Prázdné kritérium = bez omezení; vyplněné platí jen tam, kde sedí. Pro
    klienta platí nejkonkrétnější platný záznam, který na něj sedí.
    """

    SCOPE_FIELDS = ("sport_id", "sex", "age_min", "age_max", "level", "side", "mode", "speed",
                    "protocol_id")
    GENERAL_LABEL = "obecná – všichni"

    @property
    def scope_key(self) -> tuple:
        return tuple(None if getattr(self, f) in (None, "") else getattr(self, f)
                     for f in self.SCOPE_FIELDS)

    @property
    def is_general(self) -> bool:
        return all(value is None for value in self.scope_key)

    @property
    def specificity(self) -> int:
        """Čím víc kritérií záznam určuje, tím konkrétnější je."""
        return sum(bool(x) for x in [self.sport_id, self.sex, self.age_min or self.age_max,
                                     self.level, self.side, self.mode,
                                     self.speed is not None, self.protocol_id])

    @property
    def age_label(self) -> str:
        if self.age_min and self.age_max:
            return AGE_TEXT.format(f"{self.age_min}–{self.age_max}")
        if self.age_min:
            return "od " + AGE_TEXT.format(self.age_min)
        if self.age_max:
            return "do " + AGE_TEXT.format(self.age_max)
        return ""

    @property
    def is_youth(self) -> bool:
        """Skupina do 17 let: mluví se o dívkách a chlapcích, ne o ženách a mužích."""
        return bool(self.age_max and self.age_max < 18)

    @property
    def scope_label(self) -> str:
        """„florbal · ženy · 15–19 let · levá strana · test CMJ“ – nebo „obecná – všichni“."""
        parts = []
        if self.sport_id:
            parts.append(self.sport.name)
        if self.sex:
            parts.append({"F": ("ženy", "dívky"), "M": ("muži", "chlapci")}[self.sex][self.is_youth])
        if self.age_label:
            parts.append(self.age_label)
        if self.level:
            parts.append(self.get_level_display().lower())
        if self.side:
            parts.append(self.get_side_display().lower() + " strana")
        if self.mode:
            parts.append(self.get_mode_display().lower())
        if self.speed is not None:
            parts.append(f"{self.speed:g} °/s".replace(".", ","))
        if self.protocol_id:
            parts.append(f"test {self.protocol.name}")
        return " · ".join(parts) or self.GENERAL_LABEL

    def matches(self, subject, *, age=None, side: str = "", mode: str = "", speed=None,
                protocol=None) -> bool:
        """
        Sedí záznam na klienta a měření? Prázdné kritérium sedí vždy;
        vyplněné jen tam, kde sedí – věk, režim, rychlost a test, které
        neznáme, nesedí (norma pro juniory se nepoužije na neznámý věk).
        """
        if self.sport_id and self.sport_id != subject.sport_id:
            return False
        if self.sex and self.sex != subject.sex:
            return False
        if self.level and self.level != subject.level:
            return False
        if self.age_min or self.age_max:
            if age is None:
                return False
            if self.age_min and age < self.age_min:
                return False
            if self.age_max and age > self.age_max:
                return False
        # norma pro dominantní paži platí pro pravou u praváka a pro levou u leváka
        dominant = getattr(subject, "dominant_side", "") or ""
        if self.side and real_side(self.side, dominant) != real_side(side or "", dominant):
            return False
        if self.mode and self.mode != (mode or ""):
            return False
        if self.speed is not None and (speed is None or abs(self.speed - float(speed)) > 1e-6):
            return False
        if self.protocol_id:
            if isinstance(protocol, str):
                return self.protocol.code == protocol
            protocol_id = getattr(protocol, "pk", protocol)
            return protocol_id is not None and self.protocol_id == protocol_id
        return True

    def covers(self, other) -> bool:
        """Platí záznam i pro celou skupinu ``other`` – je stejná, nebo užší?"""
        if ((self.age_min or 0) > (other.age_min or 0)
                or (self.age_max or 200) < (other.age_max or 200)):
            return False
        return all(mine is None or mine == theirs for name, mine, theirs in zip(
            self.SCOPE_FIELDS, self.scope_key, other.scope_key, strict=True)
            if not name.startswith("age_"))


class ReviewedMixin:
    """Kdo navrhl a rozhodl – k zobrazení (celé jméno, u účtu bez jména přihlašovací)."""

    @property
    def decider_label(self) -> str:
        if self.decided_by_name:
            return self.decided_by_name
        return self.decided_by.get_username() if self.decided_by_id else ""

    @property
    def proposer_label(self) -> str:
        if self.proposed_by_name:
            return self.proposed_by_name
        return self.proposed_by.get_username() if self.proposed_by_id else ""


PERCENTILE_KEYS = ("5", "10", "25", "50", "75", "90", "95")
# Norma z článku v knihovně (Články → Normy z článku): odkud hodnota v článku je
# (Norm.ai["z_clanku"]); z grafu je přibližná – odečetl ji člověk klikáním.
ARTICLE_ORIGINS = {"text": "z textu článku", "tabulka": "z tabulky článku",
                   "graf": "odečteno z grafu"}


class Norm(GroupScope, ReviewedMixin, CatalogModel):
    """
    Normativní hodnota pro srovnání. Vždy s citací zdroje – bez ní není
    jasné, proti čemu se klient porovnává, a zpráva to neobhájí.

    Pro jednu skupinu (sport, pohlaví, věk, úroveň, strana, režim, rychlost,
    test) platí vždy jen jedna norma z literatury a jedny vlastní hodnoty
    laboratoře (lab_value) – zpráva pak ukáže obojí; ostatní jsou návrhy (od
    kolegy, od AI z literatury). O obecné normě rozhoduje metodik odpovědný za
    produkt testu, o normě sportu i metodik toho sportu (apps.catalog.norms).
    Nahrazená a vyřazená norma zůstává v historii.
    """

    Status = ReviewStatus

    uid = models.UUIDField("identifikátor", default=uuid.uuid4, unique=True, editable=False,
                           help_text="Stálý klíč pro přenos katalogu mezi počítači.")
    metric = models.ForeignKey(MetricDef, verbose_name="metrika", on_delete=models.CASCADE,
                               related_name="norms")
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, null=True, blank=True,
                              help_text="Prázdné = obecná norma pro všechny sporty i zaměření.")
    sex = models.CharField("pohlaví", max_length=1, blank=True,
                           choices=[("F", "Žena"), ("M", "Muž")],
                           help_text="Prázdné = obě pohlaví.")
    age_min = models.PositiveSmallIntegerField("věk od", null=True, blank=True)
    age_max = models.PositiveSmallIntegerField("věk do", null=True, blank=True)
    level = models.CharField("úroveň", max_length=20, blank=True,
                             choices=Subject.Level.choices,
                             help_text="Prázdné = všechny úrovně. Vyplněná norma platí jen "
                                       "pro klienta s touž úrovní.")
    mass_min = models.FloatField("hmotnost od (kg)", null=True, blank=True,
                                 help_text="Hmotnost klienta v den měření.")
    mass_max = models.FloatField("hmotnost do (kg)", null=True, blank=True)

    # Kvalifikátory – norma pro 210°/s je jiná než pro 300°/s a norma pro
    # dominantní stranu se nesmí použít na druhou.
    side = models.CharField("strana", max_length=10, blank=True, choices=Side.choices,
                            help_text="Prázdné = bez ohledu na stranu. Oboustranná hodnota "
                                      "sedí na normu „Oboustranně“.")
    mode = models.CharField("režim", max_length=20, blank=True,
                            choices=[c for c in Mode.choices if c[0]],
                            help_text="Prázdné = všechny režimy.")
    speed = models.FloatField("rychlost", null=True, blank=True)
    protocol = models.ForeignKey(Protocol, verbose_name="test", on_delete=models.CASCADE,
                                 null=True, blank=True, related_name="norms",
                                 help_text="Prázdné = v kterémkoli testu, kde se ukazatel měří. "
                                           "Norma z jiného přístroje nebo výpočtu nemusí být "
                                           "srovnatelná.")

    mean = models.FloatField("průměr", null=True, blank=True)
    sd = models.FloatField("směrodatná odchylka", null=True, blank=True)
    percentiles = models.JSONField("percentily", default=dict, blank=True,
                                   help_text='Např. {"10": 21.4, "50": 28.9, "90": 35.2}')

    source_citation = models.CharField("citace zdroje", max_length=500)
    source_doi = models.CharField("DOI", max_length=120, blank=True)
    sample_size = models.PositiveIntegerField("velikost vzorku", null=True, blank=True)
    article = models.ForeignKey("evidence.Article", verbose_name="článek z knihovny",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="norms")
    lab_value = models.BooleanField(
        "vlastní hodnoty laboratoře", default=False,
        help_text="Hodnoty zapsala laboratoř sama (ne z článku). Ve zprávě mohou stát vedle "
                  "normy z literatury pro tutéž skupinu.")
    note = models.TextField("poznámka", blank=True)
    detail = models.TextField("jak norma vznikla", blank=True,
                              help_text="Populace studie, věta ze zdroje, výhrady.")
    ai = models.JSONField("návrh AI", null=True, blank=True,
                          help_text="Podklady návrhu z literatury: model, citované věty, "
                                    "shoda se skupinou, výhrady.")

    # stav a rozhodnutí
    status = models.CharField("stav", max_length=10, choices=ReviewStatus.choices,
                              default=ReviewStatus.ACTIVE, db_index=True)
    reason = models.TextField("odůvodnění", blank=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="navrhl",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    proposed_by_name = models.CharField("navrhl (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodl (jméno)", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)
    replaced_by = models.ForeignKey("self", verbose_name="nahrazena normou",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    # Podmínky platnosti normy = kritéria skupiny (GroupScope) a navíc hmotnost
    # klienta v den měření (MDC a SWC skupiny hmotnost nemají).
    SCOPE_FIELDS = GroupScope.SCOPE_FIELDS + ("mass_min", "mass_max")

    @property
    def specificity(self) -> int:
        return super().specificity + bool(self.mass_min is not None or self.mass_max is not None)

    @property
    def has_mass(self) -> bool:
        return self.mass_min is not None or self.mass_max is not None

    @property
    def article_origin(self) -> str:
        """„z textu článku“, „z tabulky článku“, „odečteno z grafu“ – nebo "" (jiný původ)."""
        origin = self.ai.get("z_clanku") if isinstance(self.ai, dict) else None
        return ARTICLE_ORIGINS.get(origin, "")

    @property
    def from_graph(self) -> bool:
        return isinstance(self.ai, dict) and self.ai.get("z_clanku") == "graf"

    @property
    def mass_label(self) -> str:
        def kg(value):
            return f"{value:g}".replace(".", ",")

        if self.mass_min is not None and self.mass_max is not None:
            return f"hmotnost {kg(self.mass_min)}–{kg(self.mass_max)} kg"
        if self.mass_min is not None:
            return f"hmotnost od {kg(self.mass_min)} kg"
        if self.mass_max is not None:
            return f"hmotnost do {kg(self.mass_max)} kg"
        return ""

    @property
    def scope_label(self) -> str:
        label = super().scope_label
        if not self.has_mass:
            return label
        return self.mass_label if label == self.GENERAL_LABEL else f"{label} · {self.mass_label}"

    def matches(self, subject, *, mass=None, **where) -> bool:
        """
        Sedí norma na klienta a měření? Navíc proti kritériím skupiny hmotnost v den
        měření: norma s hmotností se nepoužije na klienta, jehož hmotnost ten den
        neznáme (jako norma pro juniory na neznámý věk).
        """
        if not super().matches(subject, **where):
            return False
        if not self.has_mass:
            return True
        if mass is None:
            return False
        if self.mass_min is not None and mass < self.mass_min:
            return False
        return not (self.mass_max is not None and mass > self.mass_max)

    class Meta:
        verbose_name = "norma"
        verbose_name_plural = "normy"
        ordering = ["metric", "sport", "sex"]
        indexes = [models.Index(fields=["metric", "sport", "sex"]),
                   models.Index(fields=["metric", "status"])]

    def __str__(self):
        return f"{self.metric.name} – {self.scope_label}"

    # --- hodnoty ----------------------------------------------------------------------

    @property
    def has_sd(self) -> bool:
        """Jde počítat z-skóre (průměr i kladná SD)?"""
        return self.mean is not None and bool(self.sd) and self.sd > 0

    def percentile_points(self) -> list[tuple[int, float]]:
        """Percentily seřazené podle pořadí: [(5, 21.4), (50, 28.9), …]."""
        points = []
        for key, value in (self.percentiles or {}).items():
            try:
                points.append((int(float(key)), float(value)))
            except (TypeError, ValueError):
                continue
        return sorted(points)

    @property
    def has_percentiles(self) -> bool:
        return bool(self.percentile_points())

    @property
    def is_usable(self) -> bool:
        """Má norma hodnoty, se kterými zpráva umí pracovat?"""
        return self.has_sd or self.has_percentiles

    def z_score(self, value: float):
        if not self.has_sd:
            return None
        return (value - self.mean) / self.sd

    def percentile_position(self, value: float) -> dict | None:
        """
        Kde v percentilech normy hodnota leží: {"low": 50, "high": 75,
        "text": "P50–P75"}; pod nejnižším „pod P5“, nad nejvyšším „nad P95“.
        Percentily se neodhadují – jen mezi těmi, které zdroj uvádí.
        """
        points = self.percentile_points()
        if not points or value is None:
            return None
        if value < points[0][1]:
            return {"low": None, "high": points[0][0], "text": f"pod P{points[0][0]}"}
        if value > points[-1][1]:
            return {"low": points[-1][0], "high": None, "text": f"nad P{points[-1][0]}"}
        for (p, v) in points:
            if abs(value - v) < 1e-9:
                return {"low": p, "high": p, "text": f"P{p}"}
        for (p1, v1), (p2, v2) in zip(points, points[1:], strict=False):
            if v1 <= value <= v2:
                return {"low": p1, "high": p2, "text": f"P{p1}–P{p2}"}
        return None

    @property
    def values_text(self) -> str:
        """„31,5 ± 4,2; percentily P25 28, P50 31, P75 35“ – nebo „bez hodnot“."""
        def cz(x):
            return f"{x:g}".replace(".", ",")
        out = []
        if self.mean is not None:
            out.append(cz(self.mean) + (f" ± {cz(self.sd)}" if self.sd else " (bez SD)"))
        if points := self.percentile_points():
            out.append("percentily " + ", ".join(f"P{p} {cz(v)}" for p, v in points))
        return "; ".join(out) or "bez hodnot"

    # --- zdroj ------------------------------------------------------------------------

    @property
    def doi_url(self) -> str:
        return f"https://doi.org/{self.source_doi}" if self.source_doi else ""

    @property
    def source_label(self) -> str:
        """Zdroj do zprávy: citace, velikost vzorku, DOI."""
        text = self.source_citation.strip()
        if self.sample_size and not re.search(r"\bn\s*=|osob", text):
            text += f" (n = {self.sample_size})"
        if self.source_doi and self.source_doi.lower() not in text.lower():
            text += f", DOI {self.source_doi}"
        return text

    @property
    def short_source(self) -> str:
        """Krátce do podkladů a popisků: „Novák et al. (2020)“ – jinak začátek citace."""
        citation = self.source_citation.strip()
        if self.lab_value:                      # „naše měření 2019–2024“ není rok vydání
            return citation[:120]
        year = re.search(r"\((\d{4})\)|\b(19|20)\d{2}\b", citation)
        first = re.split(r"[,.(]", citation, maxsplit=1)[0].strip()
        if year and first:
            y = year.group(1) or year.group(0)
            many = citation.count(",") > 1 or " et al" in citation
            return f"{first}{' et al.' if many and 'et al' not in first else ''} ({y})"
        return citation[:80]




class ChangeThreshold(GroupScope, ReviewedMixin, CatalogModel):
    """
    MDC nebo SWC ukazatele pro určitou skupinu klientů – sport či zaměření,
    pohlaví, věk, úroveň, strana, režim, rychlost, test (GroupScope, stejná
    kritéria jako u norem). Prázdné kritérium = bez omezení;
    záznam bez kritérií je obecná hodnota (ta se zrcadlí do MetricDef.mdc/swc,
    které čte zbytek aplikace bez kontextu klienta).

    Pro klienta platí nejkonkrétnější platná hodnota, která na něj sedí
    (stejně jako u norem, viz apps.catalog.thresholds). Pro jednu skupinu je
    platná vždy jen jedna hodnota; ostatní jsou návrhy (od kolegy, z normy,
    od AI z literatury). O hodnotě pro sport rozhoduje metodik toho sportu,
    o obecné hodnotě správce nebo metodik odpovědný za produkt
    testu (apps.catalog.thresholds.may_decide). Nahrazená a vyřazená hodnota
    zůstává v historii i s odůvodněním.

    MDC je vlastnost měření (přístroj, protokol, testující, populace), SWC
    vlastnost populace (0,2 × SD mezi klienty) – proto se obojí liší mezi
    skupinami a každé má vlastní zdroj.
    """

    class Kind(models.TextChoices):
        MDC = "mdc", "MDC"
        SWC = "swc", "SWC"

    Status = ReviewStatus

    class SourceKind(models.TextChoices):
        OWN_STUDY = "studie", "vlastní reliability studie"
        OWN_DATA = "data", "odhad z vlastních dat"
        LITERATURE = "literatura", "literatura"
        NORM = "norma", "z normy (0,2 × SD)"
        EXPERT = "odhad", "odborný odhad"
        EARLIER = "drive", "dřívější hodnota"

    class SwcMethod(models.TextChoices):
        SD = "sd02", "0,2 × SD mezi klienty"
        CV = "cv", "zlomek variability výkonu mezi závody"
        OTHER = "jine", "jiný způsob (viz zdroj)"

    uid = models.UUIDField("identifikátor", default=uuid.uuid4, unique=True, editable=False,
                           help_text="Stálý klíč pro přenos katalogu mezi počítači.")
    metric = models.ForeignKey(MetricDef, verbose_name="ukazatel", on_delete=models.CASCADE,
                               related_name="thresholds")
    kind = models.CharField("co", max_length=3, choices=Kind.choices)

    # platnost – prázdné = bez omezení
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, null=True, blank=True,
                              related_name="change_thresholds")
    sex = models.CharField("pohlaví", max_length=1, blank=True,
                           choices=[("F", "Žena"), ("M", "Muž")])
    age_min = models.PositiveSmallIntegerField("věk od", null=True, blank=True)
    age_max = models.PositiveSmallIntegerField("věk do", null=True, blank=True)
    level = models.CharField("úroveň", max_length=20, blank=True, choices=Subject.Level.choices)
    side = models.CharField("strana", max_length=10, blank=True, choices=Side.choices)
    mode = models.CharField("režim", max_length=20, blank=True,
                            choices=[c for c in Mode.choices if c[0]],
                            help_text="Prázdné = všechny režimy (izokinetika).")
    speed = models.FloatField("rychlost (°/s)", null=True, blank=True,
                              help_text="Prázdné = všechny rychlosti (izokinetika).")
    protocol = models.ForeignKey(Protocol, verbose_name="test", on_delete=models.CASCADE,
                                 null=True, blank=True, related_name="change_thresholds",
                                 help_text="Prázdné = v kterémkoli testu, kde se ukazatel měří.")

    # hodnota (v jednotkách ukazatele)
    value = models.FloatField("hodnota")
    typical_error = models.FloatField("typická chyba měření", null=True, blank=True)
    mdc_level = models.PositiveSmallIntegerField("hladina MDC", null=True, blank=True,
                                                 choices=[(90, "MDC90"), (95, "MDC95")])
    swc_method = models.CharField("výpočet SWC", max_length=4, blank=True,
                                  choices=SwcMethod.choices)

    # odkud hodnota je
    source_kind = models.CharField("druh zdroje", max_length=12, choices=SourceKind.choices)
    article = models.ForeignKey("evidence.Article", verbose_name="článek z knihovny",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="change_thresholds")
    norm = models.ForeignKey(Norm, verbose_name="norma", on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="+")
    citation = models.CharField("zdroj", max_length=500, blank=True)
    doi = models.CharField("DOI", max_length=120, blank=True)
    sample_size = models.PositiveIntegerField("velikost vzorku", null=True, blank=True)
    detail = models.TextField("jak hodnota vznikla", blank=True,
                              help_text="Výpočet, populace studie, věta ze zdroje.")
    ai = models.JSONField("návrh AI", null=True, blank=True,
                          help_text="Podklady návrhu z literatury: model, citované věty, "
                                    "shoda se skupinou, výhrady.")

    # stav a rozhodnutí
    status = models.CharField("stav", max_length=10, choices=ReviewStatus.choices,
                              default=ReviewStatus.PROPOSED, db_index=True)
    reason = models.TextField("odůvodnění", blank=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="navrhl",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    proposed_by_name = models.CharField("navrhl (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodl (jméno)", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)
    replaced_by = models.ForeignKey("self", verbose_name="nahrazena hodnotou",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    class Meta:
        verbose_name = "MDC/SWC pro skupinu"
        verbose_name_plural = "MDC/SWC pro skupiny"
        ordering = ["metric", "kind", "-created_at"]
        indexes = [models.Index(fields=["metric", "kind", "status"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.metric.name} – {self.scope_label}"

    # --- zdroj ------------------------------------------------------------------------

    @property
    def source_label(self) -> str:
        """Krátký popis zdroje do zprávy a do MetricDef.mdc_source."""
        if self.source_kind == self.SourceKind.EARLIER:
            return self.citation or self.get_source_kind_display()
        text = self.citation or self.get_source_kind_display()
        if self.sample_size and not re.search(r"\bn\s*=|osob", text):
            text += f" (n = {self.sample_size})"
        if self.doi and self.doi.lower() not in text.lower():
            text += f", DOI {self.doi}"
        return text

    @property
    def doi_url(self) -> str:
        return f"https://doi.org/{self.doi}" if self.doi else ""


class ThresholdSearch(TimeStampedModel):
    """
    Hledání MDC, SWC nebo normy v literatuře pro ukazatel a skupinu (návrh AI,
    apps.catalog.threshold_ai a norm_ai): stav běhu, dotazy do PubMedu a kolik
    se našlo. Nálezy jsou návrhy ChangeThreshold nebo Norm; tohle je jen
    provozní záznam (nepřenáší se s katalogem).
    """

    class SearchKind(models.TextChoices):
        MDC = "mdc", "MDC"
        SWC = "swc", "SWC"
        NORM = "nor", "norma"

    class Status(models.TextChoices):
        PENDING = "bezi", "hledá se"
        DONE = "hotovo", "hotovo"
        FAILED = "chyba", "nepodařilo se"

    metric = models.ForeignKey(MetricDef, verbose_name="ukazatel", on_delete=models.CASCADE,
                               related_name="threshold_searches")
    kind = models.CharField("co", max_length=3, choices=SearchKind.choices)
    scope = models.JSONField("skupina", default=dict, blank=True)
    scope_label = models.CharField("pro koho", max_length=300, blank=True)
    status = models.CharField("stav", max_length=8, choices=Status.choices,
                              default=Status.PENDING)
    model = models.CharField("model", max_length=120, blank=True)
    queries = models.JSONField("dotazy do PubMedu", default=list, blank=True)
    candidates = models.PositiveSmallIntegerField("článků k přečtení", default=0)
    found = models.PositiveSmallIntegerField("návrhů", default=0)
    note = models.TextField("poznámka", blank=True)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="spustil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        verbose_name = "hledání MDC/SWC v literatuře"
        verbose_name_plural = "hledání MDC/SWC v literatuře"
        ordering = ["-created_at"]


class SportFill(TimeStampedModel):
    """
    Jedno klepnutí na „Doplnit návrhy z knihovny“ v Hodnocení sportu
    (apps.catalog.chain_fill): plán úkolů pro buňky, které ve sportu chybějí, a jak
    který dopadl. Návrhy samy jsou normy, MDC, pravidla a poznatky ve svých frontách
    ke schválení; tohle je jen provozní záznam (nepřenáší se s katalogem).
    """

    class Status(models.TextChoices):
        RUNNING = "bezi", "doplňuje se"
        DONE = "hotovo", "hotovo"
        FAILED = "chyba", "nepodařilo se"

    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, related_name="fills")
    status = models.CharField("stav", max_length=8, choices=Status.choices,
                              default=Status.RUNNING)
    model = models.CharField("model", max_length=120, blank=True)
    tasks = models.JSONField("úkoly", default=list, blank=True)
    notes = models.JSONField("poznámky", default=list, blank=True)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="spustil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    finished_at = models.DateTimeField("dokončeno", null=True, blank=True)

    class Meta:
        verbose_name = "doplnění návrhů pro sport"
        verbose_name_plural = "doplnění návrhů pro sport"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Doplnění návrhů z knihovny – {self.sport}"


class ImportProfile(CatalogModel):
    """
    Jak číst export z přístroje: který typ testu patří ke kterému
    protokolu a které sloupce se importují jako které metriky.

    Je to data, ne kód – když přístroj přejmenuje sloupec nebo chcete
    sledovat další metriku, doplní se tady a nic se neprogramuje.
    """

    class Device(models.TextChoices):
        VALD_FORCEDECKS = "vald_forcedecks", "VALD ForceDecks"
        VALD_HUMANTRAK = "vald_humantrak", "VALD HumanTrak"

    # Vestavěné přístroje (VALD) mají kód z Device; přístroje přidané
    # průvodcem „vlastni:<kód>“ (viz DeviceFormat).
    device = models.CharField("přístroj", max_length=64)
    test_type = models.CharField("typ testu v exportu", max_length=120, blank=True,
                                 help_text="Přesně jak ho píše export, např. "
                                           "„Countermovement Jump“. U přístroje přidaného "
                                           "průvodcem prázdné.")
    protocol = models.ForeignKey(Protocol, verbose_name="protokol", on_delete=models.PROTECT,
                                 related_name="import_profiles")
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "profil importu"
        verbose_name_plural = "profily importu"
        ordering = ["device", "test_type"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "device", "test_type"],
                                    name="uniq_import_profile"),
        ]

    def __str__(self):
        label = f"{self.device_label}: {self.test_type}" if self.test_type else self.device_label
        return f"{label} → {self.protocol.name}"

    @property
    def device_label(self) -> str:
        if self.device.startswith(DeviceFormat.PREFIX):
            device = DeviceFormat.objects.filter(code=self.device.removeprefix(DeviceFormat.PREFIX)).first()
            return device.name if device else self.device
        return dict(self.Device.choices).get(self.device, self.device)


class ImportColumn(models.Model):
    """
    Jeden importovaný sloupec. U ForceDecks stačí zadat souhrnný sloupec
    (např. „Concentric Peak Force [N]“) – varianty „(Left)“ a „(Right)“
    se najdou samy a uloží jako levá a pravá strana.
    """

    profile = models.ForeignKey(ImportProfile, verbose_name="profil", on_delete=models.CASCADE,
                                related_name="columns")
    column = models.CharField("sloupec v exportu", max_length=200)
    metric = models.ForeignKey(MetricDef, verbose_name="metrika", on_delete=models.PROTECT,
                               related_name="import_columns")
    with_sides = models.BooleanField(
        "i levá a pravá strana", default=True,
        help_text="Importovat i varianty „(Left)“ a „(Right)“, pokud je export má. "
                  "Vypněte u časů a poměrů, kde rozdíl stran nic neříká.")
    factor = models.FloatField("násobek", default=1.0,
                               help_text="Převod hodnoty, např. −1 pro obrácení znaménka "
                                         "nebo 0,001 pro ms → s.")
    # Jen u přístrojů z průvodce: sloupec patří k jedné straně či části těla
    # („Left Arm Lean (g)“). VALD stranu pozná sám z názvu sloupce.
    side = models.CharField("strana", max_length=1, blank=True,
                            choices=[("B", "celkem / obě"), ("L", "levá"), ("R", "pravá")])
    segment = models.CharField("část těla", max_length=32, blank=True,
                               help_text="Např. paze, noha, trup.")

    class Meta:
        verbose_name = "importovaný sloupec"
        verbose_name_plural = "importované sloupce"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "column"], name="uniq_import_column"),
        ]

    def __str__(self):
        return f"{self.column} → {self.metric.code}"


class DeviceFormat(CatalogModel):
    """
    Přístroj přidaný průvodcem „Nový přístroj“ – export ve tvaru tabulky
    (CSV nebo Excel), jeden řádek = jedno měření jednoho člověka.

    Tady je, kde v souboru najít, kdo a kdy se měřil. Které sloupce se
    importují jako které metriky, je v profilu importu (ImportProfile
    s ``device = "vlastni:<kód>"``), stejně jako u VALD.
    """

    PREFIX = "vlastni:"

    name = models.CharField("název přístroje", max_length=120)
    code = models.SlugField("kód", max_length=40,
                            help_text="Vznikne z názvu a už se nemění – podle něj se "
                                      "přístroj pozná i po přenosu katalogu.")
    protocol = models.ForeignKey(Protocol, verbose_name="test", on_delete=models.PROTECT,
                                 related_name="device_formats")
    header_row = models.PositiveSmallIntegerField("řádek s názvy sloupců", default=1)
    columns_seen = models.JSONField("sloupce v souboru", default=list, blank=True,
                                    help_text="Názvy sloupců z ukázkového souboru (bez dat).")
    name_column = models.CharField("jméno a příjmení", max_length=200, blank=True)
    first_name_column = models.CharField("křestní jméno", max_length=200, blank=True)
    last_name_column = models.CharField("příjmení", max_length=200, blank=True)
    id_column = models.CharField("ID v přístroji", max_length=200, blank=True)
    birth_column = models.CharField("datum narození", max_length=200, blank=True)
    sex_column = models.CharField("pohlaví", max_length=200, blank=True)
    date_column = models.CharField("datum měření", max_length=200, blank=True)
    time_column = models.CharField("čas měření", max_length=200, blank=True)
    is_active = models.BooleanField("připravený k importu", default=False)

    IDENTITY_FIELDS = ("name_column", "first_name_column", "last_name_column", "id_column",
                       "birth_column", "sex_column", "date_column", "time_column")

    class Meta:
        verbose_name = "přístroj (vlastní formát)"
        verbose_name_plural = "přístroje (vlastní formát)"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uniq_device_format"),
        ]

    def __str__(self):
        return self.name

    @property
    def adapter_code(self) -> str:
        return f"{self.PREFIX}{self.code}"

    @property
    def identity_columns(self) -> set[str]:
        return {getattr(self, f) for f in self.IDENTITY_FIELDS if getattr(self, f)}

    def profile(self):
        return (ImportProfile.objects.filter(device=self.adapter_code)
                .prefetch_related("columns__metric").first())


class TestBattery(OrgScopedModel):
    """
    Balíček pro sport (dřív baterie testů): které protokoly se u sportu nebo jiného zaměření
    (případně kategorie) měří a v jakém pořadí. V novém testovacím dni je
    předvybraný.

    Odebrání testu z balíčku nemaže žádná naměřená data – změní jen to,
    co se bude nabízet příště.
    """

    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, related_name="batteries")
    category = models.CharField("kategorie", max_length=60, blank=True,
                                help_text="Např. „dorost“. Prázdné = platí pro celý sport "
                                          "nebo zaměření.")
    name = models.CharField("název", max_length=120, blank=True)
    note = models.TextField("poznámka", blank=True)
    retest_weeks = models.PositiveSmallIntegerField(
        "opakování po (týdnech)", null=True, blank=True,
        help_text="Doporučený odstup dalšího měření; prázdné = bez plánu opakování.")

    class Meta:
        verbose_name = "balíček pro sport"
        verbose_name_plural = "balíčky pro sport"
        ordering = ["sport__name", "category"]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        if self.name:
            return self.name
        return f"{self.sport.name} – {self.category}" if self.category else self.sport.name

    def protocols(self):
        return [item.protocol for item in self.items.select_related("protocol")]

    @classmethod
    def for_sport(cls, sport, category: str = ""):
        """Balíček zaměření pro kategorii; když pro kategorii není, tak pro celé zaměření."""
        if sport is None:
            return None
        sport_id = getattr(sport, "pk", sport)
        qs = cls.objects.filter(sport_id=sport_id)
        if category:
            exact = qs.filter(category__iexact=category).first()
            if exact:
                return exact
        return qs.filter(category="").first()

    @classmethod
    def for_subject(cls, subject):
        """Balíček pro zaměření (sport) a kategorii klienta."""
        if not subject.sport_id:
            return None
        return cls.for_sport(subject.sport_id, subject.category)


class BatteryItem(models.Model):
    battery = models.ForeignKey(TestBattery, verbose_name="balíček", on_delete=models.CASCADE,
                                related_name="items")
    protocol = models.ForeignKey(Protocol, verbose_name="protokol", on_delete=models.PROTECT,
                                 related_name="battery_items")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "test v balíčku"
        verbose_name_plural = "testy v balíčku"
        ordering = ["order", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["battery", "protocol"], name="uniq_battery_protocol"),
        ]

    def __str__(self):
        return f"{self.battery} / {self.protocol.name}"


class Questionnaire(CatalogModel):
    """
    Dotazník nebo škála, kterou vyplňuje klient (nebo za něj operátor),
    např. RPE. Otázky jsou data – další dotazník se založí v Nastavení → Dotazníky.
    """

    code = models.SlugField("kód", max_length=64)
    name = models.CharField("název", max_length=200)
    description = models.TextField("pokyn pro klienta", blank=True)
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "dotazník"
        verbose_name_plural = "dotazníky"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"],
                                    name="uniq_questionnaire_code"),
        ]

    def __str__(self):
        return self.name


class Question(models.Model):
    """
    Jedna otázka dotazníku: škála (RPE), číslo, ano/ne, jedna nebo více
    možností, text. Odpověď může být i „nevím“ nebo „netýká se“ – a to se
    nikdy nesmí zaměnit za „ne“.
    """

    class Kind(models.TextChoices):
        SCALE = "scale", "Škála (celá čísla od–do)"
        NUMBER = "number", "Číslo"
        YESNO = "yesno", "Ano / ne"
        CHOICE = "choice", "Jedna možnost"
        MULTI = "multi", "Více možností"
        TEXT = "text", "Text"

    questionnaire = models.ForeignKey(Questionnaire, verbose_name="dotazník",
                                      on_delete=models.CASCADE, related_name="questions")
    code = models.SlugField("kód", max_length=64)
    text = models.CharField("otázka", max_length=300)
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    kind = models.CharField("druh", max_length=8, choices=Kind.choices, default=Kind.SCALE)
    section = models.CharField("oddíl", max_length=120, blank=True,
                               help_text="Blok dotazníku, např. „Regenerace“.")
    help_text = models.CharField("vysvětlení", max_length=300, blank=True)
    options = models.JSONField(
        "možnosti", default=list, blank=True,
        help_text='Pro „jedna / více možností“: [{"code": "ano", "label": "Ano"}, …].')
    unit = models.CharField("jednotka", max_length=20, blank=True)
    required = models.BooleanField("povinná", default=True)
    allow_unknown = models.BooleanField("nabídnout „nevím“", default=False)
    allow_na = models.BooleanField("nabídnout „netýká se“", default=False)
    scale_min = models.SmallIntegerField("škála od", default=0)
    scale_max = models.SmallIntegerField("škála do", default=10)
    anchors = models.JSONField(
        "popisky bodů škály", default=dict, blank=True,
        help_text='Např. {"0": "klid", "10": "maximální úsilí"}. Body bez popisku '
                  "se ukážou jen číslem.")

    # Signál do semaforu připravenosti: odpověď za prahem (spánek pod 6 h,
    # ospalost KSS 7 a víc) je jeden signál. Jen u škály, čísla a ano/ne.
    class SignalOp(models.TextChoices):
        NONE = "", "bez signálu"
        LT = "<", "méně než"
        LE = "<=", "nejvýš"
        GT = ">", "víc než"
        GE = ">=", "aspoň"
        EQ = "==", "rovno"

    signal_op = models.CharField("signál, když je odpověď", max_length=2,
                                 choices=SignalOp.choices, blank=True)
    signal_value = models.FloatField("práh signálu", null=True, blank=True,
                                     help_text="U ano/ne: 1 = ano, 0 = ne.")
    signal_label = models.CharField("signál slovy", max_length=60, blank=True,
                                    help_text="Krátce do semaforu, např. „málo spánku“.")

    class Meta:
        verbose_name = "otázka"
        verbose_name_plural = "otázky"
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(fields=["questionnaire", "code"], name="uniq_question_code"),
        ]

    def __str__(self):
        return self.text

    def points(self) -> list[tuple[int, str]]:
        return [(v, self.anchors.get(str(v), "")) for v in range(self.scale_min,
                                                               self.scale_max + 1)]

    def label(self, value) -> str:
        return self.anchors.get(str(int(value)), "") if value is not None else ""

    def option_codes(self) -> list[str]:
        return [str(o.get("code", "")) for o in (self.options or []) if o.get("code")]

    def option_label(self, code: str) -> str:
        for option in self.options or []:
            if str(option.get("code", "")) == str(code):
                return str(option.get("label", code))
        return str(code)

    @property
    def has_states(self) -> bool:
        return self.allow_unknown or self.allow_na

    @property
    def has_signal(self) -> bool:
        return bool(self.signal_op) and self.signal_value is not None and self.kind in (
            self.Kind.SCALE, self.Kind.NUMBER, self.Kind.YESNO)

    def is_signal(self, value) -> bool:
        """Je odpověď ``value`` za prahem signálu? Bez prahu nebo hodnoty ne."""
        import operator

        if not self.has_signal or value is None:
            return False
        compare = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
                   "==": operator.eq}[self.signal_op]
        return compare(float(value), float(self.signal_value))

    def signal_text(self) -> str:
        """„méně než 6 h“ – práh slovy pro nápovědu a semafor."""
        if not self.has_signal:
            return ""
        if self.kind == self.Kind.YESNO:
            return "odpověď " + ("ano" if self.signal_value else "ne")
        value = f"{self.signal_value:g}".replace(".", ",")
        unit = f" {self.unit}" if self.unit else ""
        return f"{self.get_signal_op_display()} {value}{unit}"


class SettingsTransfer(OrgScopedModel):
    """
    Přenos nastavení: balíček stažený z této instance, nebo nahraný do ní
    (Nastavení → Další nastavení → Přenos nastavení). U nahraného zůstane, odkud byl, co by
    změnil (náhled) a co změnil (po načtení). Soubor se po načtení maže.
    """

    class Direction(models.TextChoices):
        OUT = "ven", "staženo"
        IN = "dovnitr", "nahráno"

    direction = models.CharField("směr", max_length=10, choices=Direction.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="kdo", null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="+")
    file = models.FileField("balíček", upload_to="prenos/", blank=True)
    original_name = models.CharField("název souboru", max_length=255, blank=True)
    source = models.CharField("odkud", max_length=200, blank=True)
    source_created = models.CharField("vytvořeno tam", max_length=40, blank=True)
    counts = models.JSONField("počty", default=dict, blank=True)
    error = models.TextField("chyba", blank=True)
    applied_at = models.DateTimeField("načteno", null=True, blank=True)

    class Meta:
        verbose_name = "přenos nastavení"
        verbose_name_plural = "přenosy nastavení"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_direction_display()} {self.created_at:%d.%m.%Y %H:%M}"

    @property
    def pending(self) -> bool:
        return self.direction == self.Direction.IN and self.applied_at is None and not self.error


# --- interní referenční hodnoty -----------------------------------------------------------------

REFERENCE_MIN_FLOOR = 5      # pod tolik klientů jdou z P25, mediánu a P75 dopočítat jednotlivci
REFERENCE_MIN_CEILING = 100
ADULT_AGE = 18               # mládež (do 18 let) se ve výchozím nastavení s dospělými nemíchá
DEFAULT_AGE_BOUNDS = (15, 18, 24, 35)    # do 14, 15–17, 18–23, 24–34, 35 a více let
AGE_BOUND_MIN, AGE_BOUND_MAX, AGE_BOUNDS_MAX = 6, 80, 12


def default_age_bounds() -> list[int]:
    return list(DEFAULT_AGE_BOUNDS)


class ReferenceRule(TimeStampedModel):
    """
    Pravidla interních referenčních hodnot (apps/analytics/reference.py): jak se
    tvoří skupiny klientů, ze kterých se počítá pásmo P25–P75.

    Obecná pravidla pracoviště (sport prázdný) nastavuje správce; vlastní pravidla
    sportu či zaměření metodik toho sportu. Sport s vlastními pravidly se obecnými
    neřídí vůbec (nedědí se po položkách) – pásmo sportu se počítá jen z
    klientů toho sportu, takže změna pravidel jednoho sportu jiný nezmění.

    Zapnutí pro celé pracoviště, z koho se počítá (souhlasy) a minimum pracoviště
    jsou na Organization a mění je jen správce; minimum sportu smí být jen vyšší.
    """

    class AgeMode(models.TextChoices):
        AGE = "vek", "přesný věk v den měření"
        BIRTH_YEAR = "rocnik", "podle ročníku – rok měření minus rok narození (jako kategorie ve sportu)"

    class SmallGroup(models.TextChoices):
        ADULTS = "dospeli", "dospělé sloučit do skupiny „dospělí“, mládeži do 18 let pásmo neukázat"
        SEPARATE = "zvlast", "dospělé sloučit do skupiny „dospělí“, mládež do „mládež do 18 let“"
        ALL = "vsechny", "sloučit všechny věky dohromady (mládež i dospělé)"
        NONE = "nic", "pásmo neukázat"

    organization = models.ForeignKey(Organization, verbose_name="pracoviště",
                                     on_delete=models.CASCADE, related_name="reference_rules")
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření", null=True,
                              blank=True, on_delete=models.CASCADE,
                              related_name="reference_rules",
                              help_text="Prázdné = obecná pravidla pracoviště.")
    enabled = models.BooleanField("ukazovat u klientů sportu", default=True)
    age_bounds = models.JSONField(
        "hranice věkových pásem", default=default_age_bounds, blank=True,
        help_text="Věk, kterým začíná další pásmo: 15, 18, 24, 35 = do 14, 15–17, 18–23, "
                  "24–34, 35 a více let. Prázdné = věk se nerozlišuje.")
    age_mode = models.CharField("věk", max_length=10, choices=AgeMode.choices,
                                default=AgeMode.AGE)
    small_group = models.CharField("když má věková skupina málo klientů", max_length=10,
                                   choices=SmallGroup.choices, default=SmallGroup.ADULTS)
    by_level = models.BooleanField("rozlišovat úroveň klienta", default=False)
    max_years = models.PositiveSmallIntegerField(
        "nejstarší započítaná hodnota (roky)", null=True, blank=True,
        help_text="Klient, jehož poslední měření je starší, do výpočtu nevstupuje. "
                  "Prázdné = bez omezení.")
    min_subjects = models.PositiveSmallIntegerField(
        "nejméně klientů ve skupině", null=True, blank=True,
        help_text="Prázdné = minimum pracoviště; jinak jen vyšší.")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="naposledy upraveno – účet",
                                   null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    changed_by_name = models.CharField("naposledy upraveno – kdo", max_length=150, blank=True)

    class Meta:
        verbose_name = "pravidla interních referencí"
        verbose_name_plural = "pravidla interních referencí"
        constraints = [
            models.UniqueConstraint(fields=["organization"], condition=models.Q(sport__isnull=True),
                                    name="uniq_reference_rule_general"),
            models.UniqueConstraint(fields=["organization", "sport"],
                                    condition=models.Q(sport__isnull=False),
                                    name="uniq_reference_rule_sport"),
        ]

    def __str__(self):
        return f"Interní reference – {self.sport.name if self.sport_id else 'obecná pravidla'}"

    @property
    def is_general(self) -> bool:
        return self.sport_id is None

    @property
    def bounds(self) -> list[int]:
        """Hranice seřazené, bez opakování a nesmyslů (z databáze i z přeneseného souboru)."""
        out = set()
        for value in self.age_bounds or []:
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if AGE_BOUND_MIN <= number <= AGE_BOUND_MAX:
                out.add(number)
        return sorted(out)[:AGE_BOUNDS_MAX]

    def bands(self) -> list[tuple]:
        """Věková pásma: [(od, do, popisek)]; od/do None = bez dolní/horní meze."""
        bounds = self.bounds
        if not bounds:
            return [(None, None, "bez rozlišení věku")]
        out = [(None, bounds[0] - 1, f"do {bounds[0] - 1} let")]
        for low, high in zip(bounds, bounds[1:], strict=False):
            out.append((low, high - 1, f"{low} let" if low == high - 1 else f"{low}–{high - 1} let"))
        out.append((bounds[-1], None, f"{bounds[-1]} a více let"))
        return out

    def band_of(self, age) -> tuple | None:
        """(od, do, popisek) pásma, do kterého věk patří; None, když věk není známý."""
        if age is None:
            return None
        for band in self.bands():
            low, high, _ = band
            if (low is None or age >= low) and (high is None or age <= high):
                return band
        return None

    def band_label(self, age) -> str:
        """Popisek věkového pásma; prázdný, když věk není známý."""
        band = self.band_of(age)
        return band[2] if band else ""

    @property
    def small_group_short(self) -> str:
        return {
            self.SmallGroup.ADULTS: "dospělí se sloučí, mládež bez pásma",
            self.SmallGroup.SEPARATE: "dospělí a mládež se sloučí zvlášť",
            self.SmallGroup.ALL: "sloučí se všechny věky",
            self.SmallGroup.NONE: "pásmo se neukáže",
        }.get(self.small_group, "")

    @property
    def bands_text(self) -> str:
        return " · ".join(label for _, _, label in self.bands())

    @property
    def mixes_youth(self) -> bool:
        """Některé pásmo obsahuje 17 i 18 let – mládež s dospělými v jednom pásmu."""
        return ADULT_AGE not in self.bounds

    def age_of(self, subject, day):
        """Věk klienta v den měření – přesně, nebo podle ročníku (rok měření − rok narození)."""
        if self.age_mode == self.AgeMode.BIRTH_YEAR:
            birth = subject.birth_date
            year = birth.year if birth else subject.birth_year
            return day.year - year if year else None
        return subject.age_on(day)

    def effective_min(self, organization) -> int:
        """Minimum skupiny: nejméně REFERENCE_MIN_FLOOR, minimum pracoviště, pravidlo jen výš."""
        org_min = organization.reference_min_subjects if organization is not None else 8
        return max(REFERENCE_MIN_FLOOR, org_min or 0, self.min_subjects or 0)

    @property
    def changed_label(self) -> str:
        if self.changed_by_name:
            return self.changed_by_name
        return self.changed_by.get_username() if self.changed_by_id else ""


# --- nároky sportu -------------------------------------------------------------------

class Ability(CatalogModel):
    """
    Schopnost (pohybová kvalita) – co testy měří a co sporty různě potřebují:
    maximální síla, výbušná síla, vytrvalost, síla a vyváženost ramene… Samotný
    ukazatel čtenáři zprávy nic neřekne; teprve schopnost dává číslům smysl
    („výška výskoku“ → výbušná síla nohou). Které schopnosti v kterém sportu
    rozhodují a čím se měří, říkají nároky sportu (SportDemand).
    """

    code = models.SlugField("kód", max_length=40)
    name = models.CharField("název", max_length=120)
    client_text = models.TextField(
        "co to je – pro klienta", blank=True,
        help_text="Jedna věta laicky. Ukáže se ve zprávě u schopnosti.")
    order = models.PositiveSmallIntegerField("pořadí", default=0)
    is_active = models.BooleanField("aktivní", default=True)

    class Meta:
        verbose_name = "schopnost"
        verbose_name_plural = "schopnosti"
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"],
                                    name="uniq_ability_code_per_org"),
        ]

    def __str__(self):
        return self.name


class SportDemand(ReviewedMixin, TimeStampedModel):
    """
    Nárok sportu: jedna schopnost, jak moc v tomto sportu (zaměření) rozhoduje, proč
    a kterými ukazateli se měří. Z nároků sportu zpráva pozná, co je u klienta
    silná stránka a kde je rezerva (apps.reports.sport_profile) – a seřadí to
    podle toho, co je pro sport důležité.

    Nároky jsou know-how pracoviště: navrhnout je může kdokoli s nastavením sportů
    (nebo aplikace z literatury), platit začnou, až je metodik sportu přijme.
    """

    class Importance(models.IntegerChoices):
        KEY = 3, "rozhodující"
        IMPORTANT = 2, "důležitá"
        SUPPORTING = 1, "doplňková"

    class Status(models.TextChoices):
        PROPOSED = "navrh", "návrh"
        ACTIVE = "plati", "platí"
        RETIRED = "vyrazeno", "vyřazeno"

    uid = models.UUIDField("identifikátor", default=uuid.uuid4, unique=True, editable=False,
                           help_text="Stálý klíč pro přenos katalogu mezi počítači.")
    sport = models.ForeignKey("subjects.Sport", verbose_name="sport nebo zaměření",
                              on_delete=models.CASCADE, related_name="demands")
    ability = models.ForeignKey(Ability, verbose_name="schopnost", on_delete=models.PROTECT,
                                related_name="demands")
    importance = models.PositiveSmallIntegerField("důležitost", choices=Importance.choices,
                                                  default=Importance.IMPORTANT)
    why = models.TextField(
        "proč na ní ve sportu záleží – pro klienta", blank=True,
        help_text="Jedna až dvě věty bez čísel: k čemu klient schopnost ve hře nebo závodě "
                  "potřebuje. Ukáže se ve zprávě u silných stránek a rezerv.")
    rests_on = models.JSONField(
        "na kterých dalších schopnostech stojí", default=list, blank=True,
        help_text="Kódy schopností sportu. Když je tahle u klienta rezervou, zpráva řekne, co "
                  "z nich už v pořádku má a kde je rezerva i tam.")
    note = models.TextField("interní poznámka", blank=True)
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.PROPOSED, db_index=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="navrhl",
                                    on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    proposed_by_name = models.CharField("navrhl (jméno)", max_length=150, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_by_name = models.CharField("rozhodl (jméno)", max_length=150, blank=True)
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)

    class Meta:
        verbose_name = "nárok sportu"
        verbose_name_plural = "nároky sportu"
        ordering = ["sport", "-importance", "ability__order", "ability__name"]
        constraints = [
            models.UniqueConstraint(fields=["sport", "ability"], name="uniq_demand_sport_ability"),
        ]

    def __str__(self):
        return f"{self.sport} – {self.ability} ({self.get_importance_display()})"

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class DemandIndicator(models.Model):
    """
    Ukazatel, kterým se schopnost v daném sportu měří, a případně jeho cílové pásmo.

    Cílové pásmo vyplňte jen tam, kde platí pro všechny klienty sportu (poměry
    a indexy, dohodnuté hranice). Bez něj se postavení klienta bere z normy,
    která pro něj platí (sport, pohlaví, věk, úroveň) – ta se nastavuje u ukazatele.
    """

    demand = models.ForeignKey(SportDemand, verbose_name="nárok sportu", on_delete=models.CASCADE,
                               related_name="indicators")
    metric = models.ForeignKey(MetricDef, verbose_name="ukazatel", on_delete=models.PROTECT,
                               related_name="demand_indicators")
    target_low = models.FloatField("cílové pásmo od", null=True, blank=True)
    target_high = models.FloatField("cílové pásmo do", null=True, blank=True)
    target_source = models.CharField(
        "odkud cílové pásmo je", max_length=300, blank=True,
        help_text="Citace, nebo dohoda pracoviště (kdo a kdy).")
    order = models.PositiveSmallIntegerField("pořadí", default=0)

    class Meta:
        verbose_name = "ukazatel nároku sportu"
        verbose_name_plural = "ukazatele nároků sportu"
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["demand", "metric"], name="uniq_demand_metric"),
        ]

    def __str__(self):
        return f"{self.demand.ability} ← {self.metric.name}"

    @property
    def has_target(self) -> bool:
        return self.target_low is not None or self.target_high is not None

    @property
    def target_label(self) -> str:
        """„0,60–0,80“, „od 35“, „do 1,05“ – v jednotkách ukazatele."""
        def cz(value):
            return f"{value:.{self.metric.decimals}f}".replace(".", ",")

        unit = "" if self.metric.unit in ("", "-") else f" {self.metric.unit}"
        if self.target_low is not None and self.target_high is not None:
            return f"{cz(self.target_low)}–{cz(self.target_high)}{unit}"
        if self.target_low is not None:
            return f"od {cz(self.target_low)}{unit}"
        if self.target_high is not None:
            return f"do {cz(self.target_high)}{unit}"
        return ""
