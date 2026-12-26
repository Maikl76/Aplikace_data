"""
Klienti, jejich identita a souhlasy.

Zásada: v provozních tabulkách nefiguruje jméno, jen pseudonymní ``code``.
Jméno žije v ``SubjectIdentity``, šifrovaně a s vlastním oprávněním.
(Původní aplikace používala klíč "Jan Novák, 1998-03-12" – přesně to,
čemu se tady vyhýbáme.)
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import OrgScopedModel, TimeStampedModel

from . import crypto


class Sex(models.TextChoices):
    FEMALE = "F", "Žena"
    MALE = "M", "Muž"
    OTHER = "X", "Jiné / neuvedeno"


class Sport(OrgScopedModel):
    """
    Zaměření klienta: sport (florbal, tenis), nebo jiné zaměření bez sportu
    (kondice a zdraví, armádní testování) – pro rekreanty a skupiny, které
    nesportují závodně. Na zaměření se váže balíček testů, normy, pravidla,
    týmy i rozsah účtu; druh mění popisky („Sport“ / „Zaměření“) a jiné
    zaměření nemá sezónu (srovnání od začátku sezóny se u něj neukazuje).
    (Kódem se model jmenuje Sport – vznikl dřív než jiná zaměření.)
    """

    class Kind(models.TextChoices):
        SPORT = "sport", "Sport"
        OTHER = "jine", "Jiné zaměření"

    name = models.CharField("název", max_length=100)
    code = models.SlugField("kód", max_length=32)
    kind = models.CharField(
        "druh", max_length=10, choices=Kind.choices, default=Kind.SPORT,
        help_text="Sport, nebo jiné zaměření bez sportu (např. kondice a zdraví).")
    # Od tohoto měsíce se počítá „od začátku sezóny“ (florbal září, atletika
    # listopad). Prázdné = kalendářní rok.
    season_start_month = models.PositiveSmallIntegerField(
        "začátek sezóny (měsíc)", null=True, blank=True,
        help_text="1–12; od tohoto měsíce se srovnává „od začátku sezóny“. Prázdné = leden.")

    class Meta:
        verbose_name = "zaměření"
        verbose_name_plural = "zaměření"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uniq_sport_code_per_org"),
        ]

    def __str__(self):
        return self.name

    @property
    def is_sport(self) -> bool:
        return self.kind == self.Kind.SPORT

    @property
    def kind_label(self) -> str:
        """Nadpis u klienta: „Sport“, nebo „Zaměření“."""
        return "Sport" if self.is_sport else "Zaměření"

    @property
    def phrase(self) -> str:
        """„sport Atletika“ / „zaměření Kondice a zdraví“ – do vět s předložkou (pro, za)."""
        return f"{self.kind_label.lower()} {self.name}"


class Team(OrgScopedModel):
    name = models.CharField("název", max_length=120)
    sport = models.ForeignKey(Sport, verbose_name="sport nebo zaměření", on_delete=models.PROTECT,
                              related_name="teams")

    class Meta:
        verbose_name = "tým"
        verbose_name_plural = "týmy"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Subject(OrgScopedModel):
    """Měřená osoba. Navenek vystupuje pod pseudonymním kódem."""

    class Level(models.TextChoices):
        RECREATIONAL = "rec", "Rekreační"
        TRAINED = "trained", "Trénovaný"
        NATIONAL = "national", "Národní úroveň"
        INTERNATIONAL = "intl", "Mezinárodní úroveň"

    code = models.CharField("kód", max_length=32, db_index=True,
                            help_text="Pseudonym, např. FTVS-0001. Nikdy neobsahuje jméno.")
    sport = models.ForeignKey(Sport, verbose_name="sport nebo zaměření", on_delete=models.PROTECT,
                              related_name="subjects", null=True, blank=True)
    team = models.ForeignKey(Team, verbose_name="tým", on_delete=models.SET_NULL,
                             related_name="subjects", null=True, blank=True)
    # Na co klient přichází – vedle sportu, nebo místo něj. Co se u něj měří, si karta doplní
    # sama (apps/subjects/products.py).
    products = models.ManyToManyField("catalog.TestKind", verbose_name="produkty", blank=True,
                                      related_name="clients",
                                      help_text="Na co klient přichází. Nemusí mít sport.")
    sex = models.CharField("pohlaví", max_length=1, choices=Sex.choices, default=Sex.OTHER)
    birth_year = models.PositiveSmallIntegerField("rok narození", null=True, blank=True,
                                                  help_text="Jen rok. Přesné datum je šifrovaně "
                                                            "v identitě klienta.")
    category = models.CharField("kategorie", max_length=60, blank=True,
                                help_text="Věková nebo výkonnostní kategorie, např. „dorost“. "
                                          "Podle ní se vybírá balíček testů.")
    level = models.CharField("úroveň", max_length=20, choices=Level.choices,
                             default=Level.TRAINED)
    dominant_side = models.CharField("dominantní strana", max_length=1,
                                     choices=[("L", "Levá"), ("R", "Pravá")], blank=True)
    source_key = models.CharField("klíč zdroje", max_length=64, blank=True, db_index=True,
                                  help_text="Hash identifikačních údajů ze zdrojového souboru. "
                                            "Umožňuje opakovaný import téže osoby, aniž by se "
                                            "kamkoli ukládalo jméno.")
    is_active = models.BooleanField("aktivní", default=True)
    note = models.TextField("poznámka", blank=True,
                            help_text="Provozní poznámka. Nikdy diagnózy ani zdravotní údaje.")
    retest_weeks = models.PositiveSmallIntegerField(
        "vlastní interval opakování (týdny)", null=True, blank=True,
        help_text="Prázdné = podle balíčku pro sport.")
    next_test_date = models.DateField(
        "další měření naplánováno na", null=True, blank=True,
        help_text="Konkrétní termín má přednost před intervalem; po měření přestane platit.")
    # Výchozí měření: den, ke kterému se vztahují další měření (začátek studie,
    # před soustředěním). Změna proti němu se posuzuje stejně jako proti minule –
    # přes MDC. Bez něj se srovnává jen s minulým měřením, sezónou a maximem.
    baseline_date = models.DateField(
        "výchozí měření", null=True, blank=True,
        help_text="Testovací den, proti kterému se posuzují další měření.")
    baseline_label = models.CharField(
        "popis výchozího měření", max_length=80, blank=True,
        help_text="Např. „začátek studie“, „před soustředěním“.")

    class Meta:
        verbose_name = "klient"
        verbose_name_plural = "klienti"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uniq_subject_code_per_org"),
        ]

    def __str__(self):
        return self.code

    @property
    def comes_for(self) -> str:
        """Čím se klient v seznamech pozná: sport, u klienta bez sportu na co přichází."""
        if self.sport_id:
            return self.sport.name
        return ", ".join(kind.name for kind in self.products.all()) or "bez sportu"

    @property
    def age(self):
        return self.age_on(timezone.localdate())

    def age_on(self, day=None):
        """
        Věk v daný den (např. v den testování). S datem narození z identity
        přesně, jinak jen podle roku narození – pak může být o rok vedle.
        """
        day = day or timezone.localdate()
        birth = self.birth_date
        if birth:
            return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))
        if not self.birth_year:
            return None
        return day.year - self.birth_year

    @property
    def birth_date(self):
        """Datum narození ze šifrované identity (bez klíče nebo identity None)."""
        if not hasattr(self, "_birth_date"):
            self._birth_date = None
            try:
                self._birth_date = self.identity.birth_date
            except Exception:  # bez identity, bez klíče, jiný klíč
                pass
        return self._birth_date

    def display_for(self, user):
        """Jméno jen těm, kdo na ně mají mít nárok; ostatním pseudonym."""
        from .access import may_see_name

        if may_see_name(user, self) and hasattr(self, "identity"):
            return self.identity.full_name or self.code
        return self.code


class SubjectExternalId(TimeStampedModel):
    """
    Jak klienta znají přístroje a jiné systémy – např. ID ve VALD Hubu.

    Import podle toho pozná, komu soubor patří, i když se jméno ve zdroji
    napíše jinak. Identifikátory odvozené ze jména se ukládají jen jako
    hash (``system`` začíná na „hash_“).
    """

    class System(models.TextChoices):
        VALD = "vald", "VALD – ID klienta"
        EXTID = "extid", "VALD – ExtId"
        DEVICE = "pristroj", "ID v jiném přístroji"
        NAME_BIRTH = "hash_jmeno_narozeni", "Jméno a datum narození (hash)"
        NAME = "hash_jmeno", "Jméno (hash)"

    subject = models.ForeignKey(Subject, verbose_name="klient", on_delete=models.CASCADE,
                                related_name="external_ids")
    system = models.CharField("systém", max_length=32, choices=System.choices)
    value = models.CharField("hodnota", max_length=128, db_index=True)

    class Meta:
        verbose_name = "identifikátor v jiném systému"
        verbose_name_plural = "identifikátory v jiných systémech"
        constraints = [
            models.UniqueConstraint(fields=["subject", "system", "value"],
                                    name="uniq_subject_external_id"),
        ]

    def __str__(self):
        return f"{self.subject.code}: {self.get_system_display()}"


class SubjectIdentity(TimeStampedModel):
    """
    Oddělený trezor. Obsah je šifrovaný, klíč je v konfiguraci aplikace.
    Přístup se loguje do auditu.
    """

    subject = models.OneToOneField(Subject, verbose_name="klient",
                                   on_delete=models.CASCADE, related_name="identity")
    # Účet klienta (role Klient). Vazba účet–klient je osobní údaj,
    # proto bydlí tady v trezoru, ne v provozních tabulkách.
    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name="účet klienta",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="own_identity")
    first_name_enc = models.TextField("jméno (šifrovaně)", blank=True)
    last_name_enc = models.TextField("příjmení (šifrovaně)", blank=True)
    email_enc = models.TextField("e-mail (šifrovaně)", blank=True)
    phone_enc = models.TextField("telefon (šifrovaně)", blank=True)
    birth_date_enc = models.TextField("datum narození (šifrovaně)", blank=True)
    last_name_hash = models.CharField("hash příjmení", max_length=64, blank=True, db_index=True,
                                      help_text="Umožňuje přesné vyhledání bez dešifrování.")

    class Meta:
        verbose_name = "identita klienta"
        verbose_name_plural = "identity klientů"

    def __str__(self):
        return f"identita {self.subject.code}"

    def set_names(self, first_name: str, last_name: str):
        self.first_name_enc = crypto.encrypt(first_name)
        self.last_name_enc = crypto.encrypt(last_name)
        self.last_name_hash = crypto.search_hash(last_name)

    @property
    def first_name(self) -> str:
        return crypto.decrypt(self.first_name_enc)

    @property
    def last_name(self) -> str:
        return crypto.decrypt(self.last_name_enc)

    @property
    def birth_date(self):
        from datetime import date

        text = crypto.decrypt(self.birth_date_enc)
        return date.fromisoformat(text) if text else None

    def set_birth_date(self, value):
        self.birth_date_enc = crypto.encrypt(value.isoformat()) if value else ""

    @property
    def email(self) -> str:
        return crypto.decrypt(self.email_enc)

    @property
    def phone(self) -> str:
        return crypto.decrypt(self.phone_enc)

    @property
    def full_name(self) -> str:
        first = crypto.decrypt(self.first_name_enc)
        last = crypto.decrypt(self.last_name_enc)
        return f"{first} {last}".strip()

    @classmethod
    def find_by_last_name(cls, last_name: str):
        return cls.objects.filter(last_name_hash=crypto.search_hash(last_name))


class Guardian(TimeStampedModel):
    """
    Zákonný zástupce nezletilého klienta: účet, který za něj vidí výsledky
    a spravuje souhlasy. Jeden rodič může zastupovat víc dětí.
    """

    identity = models.ForeignKey(SubjectIdentity, verbose_name="klient",
                                 on_delete=models.CASCADE, related_name="guardians")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="účet zástupce",
                             on_delete=models.CASCADE, related_name="guardian_of")

    class Meta:
        verbose_name = "zákonný zástupce"
        verbose_name_plural = "zákonní zástupci"
        constraints = [
            models.UniqueConstraint(fields=["identity", "user"], name="uniq_guardian"),
        ]

    def __str__(self):
        return f"zástupce {self.identity.subject.code}"


class Goal(TimeStampedModel):
    """
    Cíl klíčového ukazatele domluvený diagnostikem s trenérem: cílová
    hodnota a dokdy. Postup k cíli se počítá z hodnoty dne téže řady, jakou
    mají dlaždice a grafy (celek / obě strany), a posuzuje se proti MDC.
    """

    subject = models.ForeignKey(Subject, verbose_name="klient", on_delete=models.CASCADE,
                                related_name="goals")
    metric = models.ForeignKey("catalog.MetricDef", verbose_name="ukazatel",
                               on_delete=models.PROTECT, related_name="goals")
    target_value = models.FloatField("cílová hodnota")
    due_date = models.DateField("dokdy", null=True, blank=True)
    note = models.CharField("poznámka", max_length=200, blank=True,
                            help_text="Např. s kým je cíl domluvený. Bez zdravotních údajů.")
    # Výchozí bod pro ukazatel postupu: hodnota a datum posledního měření
    # ve chvíli, kdy cíl vznikl.
    start_value = models.FloatField("výchozí hodnota", null=True, blank=True)
    start_date = models.DateField("výchozí měření", null=True, blank=True)
    set_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="nastavil",
                               on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="+")
    is_active = models.BooleanField("platí", default=True)

    class Meta:
        verbose_name = "cíl"
        verbose_name_plural = "cíle"
        ordering = ["due_date", "-created_at"]

    def __str__(self):
        return f"{self.subject.code}: {self.metric.name} → {self.target_value:g}"


class RetestReminder(TimeStampedModel):
    """
    Odeslaná připomínka dalšího měření: aby se neposílala dvakrát a bylo
    vidět, kdy a kam odešla. Adresy se neukládají, jen jejich počet.
    """

    subject = models.ForeignKey(Subject, verbose_name="klient", on_delete=models.CASCADE,
                                related_name="retest_reminders")
    due_date = models.DateField("termín, ke kterému se připomínalo", null=True, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="poslal",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+", help_text="Prázdné = automaticky.")
    manual = models.BooleanField("ručně z karty klienta", default=False)
    recipients = models.PositiveSmallIntegerField("počet adres", default=1)

    class Meta:
        verbose_name = "připomínka měření"
        verbose_name_plural = "připomínky měření"
        ordering = ["-created_at"]

    def __str__(self):
        return f"připomínka {self.subject.code} {self.created_at:%d.%m.%Y}"


class AccountInvitation(TimeStampedModel):
    """
    Pozvánka k účtu: odkaz nebo QR, který laboratoř předá klientovi nebo
    zákonnému zástupci. Jednorázová, s omezenou platností – vytištěný kód
    nesmí po roce otevřít účet někomu jinému.
    """

    class Kind(models.TextChoices):
        ATHLETE = "athlete", "klient"
        GUARDIAN = "guardian", "zákonný zástupce"

    subject = models.ForeignKey(Subject, verbose_name="klient", on_delete=models.CASCADE,
                                related_name="invitations")
    kind = models.CharField("pro koho", max_length=10, choices=Kind.choices)
    token = models.CharField("klíč odkazu", max_length=64, unique=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="vytvořil",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    expires_at = models.DateTimeField("platí do")
    used_at = models.DateTimeField("použito", null=True, blank=True)
    used_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="použil",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")

    class Meta:
        verbose_name = "pozvánka k účtu"
        verbose_name_plural = "pozvánky k účtu"
        ordering = ["-created_at"]

    def __str__(self):
        return f"pozvánka {self.subject.code} ({self.get_kind_display()})"

    @property
    def is_valid(self) -> bool:
        return self.used_at is None and self.expires_at > timezone.now()

    @property
    def for_whom(self) -> str:
        """Do věty „Pozvánka pro …“: klienta, nebo zákonného zástupce klienta."""
        return ("klienta" if self.kind == self.Kind.ATHLETE
                else "zákonného zástupce klienta")


class Sharing(TimeStampedModel):
    """
    Sdílení výsledků klienta s trenérem.

    Platí jen potvrzené klientem (nebo zákonným zástupcem) v jeho účtu –
    tým v aplikaci je organizační skupina laboratoře, ne právní titul k datům.
    Trenér vidí klienta jen po dobu aktivního sdílení, pak ani pod kódem.
    """

    class Status(models.TextChoices):
        REQUESTED = "requested", "čeká na potvrzení klientem"
        ACTIVE = "active", "aktivní"
        REVOKED = "revoked", "odvoláno"
        DECLINED = "declined", "odmítnuto"

    subject = models.ForeignKey(Subject, verbose_name="klient", on_delete=models.CASCADE,
                                related_name="sharings")
    coach = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="trenér",
                              on_delete=models.CASCADE, related_name="sharings",
                              limit_choices_to={"role": "coach"})
    status = models.CharField("stav", max_length=10, choices=Status.choices,
                              default=Status.REQUESTED)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="požádal",
                                     on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="rozhodl",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField("rozhodnuto", null=True, blank=True)
    consent = models.ForeignKey("Consent", verbose_name="souhlas", on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="sharings")
    note = models.CharField("poznámka", max_length=200, blank=True)

    class Meta:
        verbose_name = "sdílení s trenérem"
        verbose_name_plural = "sdílení s trenéry"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["subject", "coach"], name="uniq_sharing"),
        ]

    def __str__(self):
        return f"{self.subject.code} → {self.coach}: {self.get_status_display()}"

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class Consent(TimeStampedModel):
    """
    Souhlas je entita s rozsahem a platností, ne zaškrtávátko. Odvolat
    jde po částech – aplikace to musí respektovat (např. přestat vydávat
    zprávu poskytovateli zdravotních služeb).
    """

    class Scope(models.TextChoices):
        TESTING = "testing", "Funkční testování"
        LONGITUDINAL = "longitudinal", "Opakované měření a sledování v čase"
        REPORT_HANDOVER = "handover", "Předání zprávy poskytovateli zdravotních služeb"
        RESEARCH = "research", "Sekundární použití pro výzkum (anonymizovaně)"
        GENETICS = "genetics", "Genetická data"
        MICROBIOME = "microbiome", "Mikrobiom"
        COACH = "coach", "Sdílení výsledků s trenérem"

    subject = models.ForeignKey(Subject, verbose_name="klient",
                                on_delete=models.CASCADE, related_name="consents")
    scope = models.CharField("rozsah", max_length=20, choices=Scope.choices)
    granted_on = models.DateField("uděleno")
    valid_until = models.DateField("platnost do", null=True, blank=True)
    revoked_on = models.DateField("odvoláno", null=True, blank=True)
    document = models.FileField("podepsaný dokument", upload_to="consents/", blank=True)
    note = models.CharField("poznámka", max_length=255, blank=True)

    class Meta:
        verbose_name = "souhlas"
        verbose_name_plural = "souhlasy"
        ordering = ["-granted_on"]

    def __str__(self):
        return f"{self.subject.code} – {self.get_scope_display()}"

    @property
    def is_valid(self) -> bool:
        today = timezone.localdate()
        if self.revoked_on and self.revoked_on <= today:
            return False
        if self.valid_until and self.valid_until < today:
            return False
        return self.granted_on <= today

    @classmethod
    def has(cls, subject, scope) -> bool:
        return any(c.is_valid for c in subject.consents.filter(scope=scope))
