"""
Přístup účtů laboratoře: kdo na co vidí a co smí.

Jediné místo, kde se rozhoduje. Role (správce, laborant, metodik,
výzkumník) je šablona výchozích hodnot; správce položky upraví u účtu
v Kolegové → Přístup. Dvě nezávislé věci:

* rozsah dat – sporty (všechny, nebo vybrané; volitelně jen týmy),
  jména klientů, genetika, externí vyšetření, objednávky;
* oprávnění – měření, klienti, koncepty zpráv, vydávání zpráv,
  nastavení sportů, nastavení testů (po metodikách = rodinách testů),
  exporty, úpravy knihovny článků.

Správce má vždy vše. Portálové role (klient, trenér) sem nepatří –
jejich rozsah určuje účet a sdílení (apps.subjects.access). Dotazy
filtruje OrgScopedQuerySet.for_user přes scope_queryset, celé sekce
hlídá middleware, klíčové akce pohledy přes can() nebo require().
"""

from dataclasses import dataclass
from functools import wraps

from django.db.models import Q
from django.shortcuts import render

from .models import Access, Role

PORTAL_ROLES = (Role.ATHLETE, Role.COACH)
LAB_ROLES = (Role.ADMIN, Role.LAB, Role.METHODOLOGIST, Role.RESEARCHER)
# role zakládané jako účet kolegy s vlastním přístupem (správce má vše)
SCOPED_ROLES = (Role.LAB, Role.METHODOLOGIST, Role.RESEARCHER)

# skupiny položek pro editor: (nadpis, [(klíč, popisek, vysvětlení)])
GROUPS = [
    ("Na co vidí", [
        ("names", "Jména klientů",
         "Jinak jen kódy. Jména jsou šifrovaná a bez tohoto oprávnění se nedešifrují."),
        ("genetics", "Genetika klientů",
         "Klienti genetiky v rozsahu: souhlas, výsledky, dotazníky a zprávy. Texty genů "
         "(znalostní báze) čte každý v laboratoři i bez tohoto oprávnění."),
        ("exams", "Externí vyšetření",
         "Lékařská vyšetření a omezení zátěže na kartě klienta."),
        ("bookings", "Objednávky",
         "Žádosti klientů o testování včetně kontaktů a zdravotních údajů."),
    ]),
    ("Co smí", [
        ("measure", "Zadávat a importovat měření",
         "Testovací dny, hodnoty, režim u přístroje, import exportů z přístroje."),
        ("subjects_edit", "Klienti",
         "Zakládat a upravovat klienty, souhlasy, pozvánky do portálu, sdílení, plán a cíle."),
        ("reports_draft", "Připravovat zprávy",
         "Psát a upravovat zprávy k vydání, posuzovat plnění doporučení."),
        ("reports_release", "Vydávat a předávat zprávy",
         "Vydání, upozornění, předání lékaři, nová verze. Kdo vydává, smí zprávy i připravovat."),
    ]),
    ("Nastavení", [
        ("settings_sports", "Zaměření a baterie, normy, pravidla, dotazníky, interní reference "
                            "sportu, vzhled zpráv",
         "Pro sporty a zaměření v rozsahu účtu; u testů v jejich bateriích i popisy pro klienta."),
        ("settings_tests", "Testy, ukazatele, MDC, popisy, přístroje",
         "Pro produkty, za které účet odpovídá."),
        ("exports", "Exporty dat", "CSV týmového přehledu, výzkumný export."),
        ("articles", "Úpravy knihovny článků", "Zařazovat a upravovat články; číst může každý."),
    ]),
]
FLAGS = tuple(key for _, items in GROUPS for key, _, _ in items)
LABELS = {key: label for _, items in GROUPS for key, label, _ in items}
HELP = {key: text for _, items in GROUPS for key, _, text in items}
SHORT = {"names": "jména", "genetics": "genetika", "exams": "vyšetření", "bookings": "objednávky",
         "measure": "měření", "subjects_edit": "klienti", "reports_draft": "příprava zpráv",
         "reports_release": "vydávání zpráv", "settings_sports": "nastavení sportů",
         "settings_tests": "nastavení testů", "exports": "exporty", "articles": "články"}

# Výchozí šablony podle role. Laborant měří a tvoří koncepty, nevydává;
# metodik vydává pro své sporty a nastavuje, ale bez jmen; výzkumník jen čte.
PRESETS = {
    Role.ADMIN: dict.fromkeys(FLAGS, True),
    Role.LAB: {"names": True, "genetics": False, "exams": True, "bookings": True,
               "measure": True, "subjects_edit": True, "reports_draft": True,
               "reports_release": False, "settings_sports": False, "settings_tests": False,
               "exports": False, "articles": False},
    Role.METHODOLOGIST: {"names": False, "genetics": False, "exams": False, "bookings": False,
                         "measure": False, "subjects_edit": False, "reports_draft": True,
                         "reports_release": True, "settings_sports": True, "settings_tests": True,
                         "exports": True, "articles": True},
    Role.RESEARCHER: dict.fromkeys(FLAGS, False),
}

REASONS = {
    "manage": "Tohle nastavuje správce.",
    "names": "Jména klientů vidí jen účet s tímto oprávněním.",
    "genetics": "Genetiku vidí jen účet s přístupem ke genetice.",
    "exams": "Externí vyšetření vidí a zapisuje jen účet s tímto oprávněním.",
    "bookings": "Objednávky vyřizuje jen účet s tímto oprávněním.",
    "measure": "Zadávat a importovat měření smí jen účet s oprávněním k měření.",
    "subjects_edit": "Údaje klientů upravuje jen účet s tímto oprávněním.",
    "reports_draft": "Zprávy připravuje jen účet s tímto oprávněním.",
    "reports_release": "Zprávy vydává správce nebo metodik sportu.",
    "settings_sports": "Zaměření, baterie, normy, pravidla a dotazníky nastavuje správce nebo "
                       "metodik sportu.",
    "settings_tests": "Produkty, testy, ukazatele, MDC a přístroje nastavuje správce nebo "
                      "metodik odpovědný za produkt.",
    "exports": "Exporty dat smí jen účet s tímto oprávněním.",
    "articles": "Knihovnu článků upravuje správce nebo metodik.",
}
HINT = " Přístup nastavuje správce v Kolegové → Přístup."


def reason(key: str) -> str:
    return REASONS.get(key, "Na tohle účet nemá oprávnění.") + HINT


def preset(role: str) -> dict:
    return dict(PRESETS.get(role, PRESETS[Role.RESEARCHER]))


def manage(user) -> bool:
    """Správa pracoviště: kolegové a přístupy, pracoviště, provoz, klíče a model."""
    return bool(user is not None and getattr(user, "is_authenticated", False)
                and (user.is_superuser or getattr(user, "role", "") == Role.ADMIN))


def is_lab(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", False)
                and (user.is_superuser or getattr(user, "role", "") in LAB_ROLES))


def profile(user):
    """Záznam přístupu účtu (vznikne ze šablony role, když chybí); None mimo laboratoř."""
    if not is_lab(user) or getattr(user, "role", "") in PORTAL_ROLES:
        return None
    cached = getattr(user, "_access_profile", None)
    if cached is None:
        from . import entrance

        if entrance.is_outer():
            # Vnější vchod přístupy nezakládá ani nemění: účet bez záznamu tu nesmí nic,
            # dokud mu ho správce v laboratoři nenastaví (Kolegové → Přístup).
            cached = Access.objects.filter(user=user).first()
            if cached is None:
                return None
        else:
            cached, _ = Access.objects.get_or_create(user=user, defaults=preset(user.role))
        user._access_profile = cached
    return cached


def forget(user) -> None:
    """Po změně přístupu zahodit, co si účet pamatuje (v testech a editoru)."""
    for name in ("_access_profile", "_access_scope"):
        if hasattr(user, name):
            delattr(user, name)


def can(user, key: str) -> bool:
    """Smí účet danou věc? Správce vše, portálové role nic z laboratoře."""
    if key == "manage":
        return manage(user)
    if not is_lab(user):
        return False
    if user.is_superuser or user.role == Role.ADMIN:
        return True
    access = profile(user)
    if access is None:
        return False
    if key == "reports_draft" and access.reports_release:
        return True                 # vydání ukládá text na stránce – kdo vydává, ten i připravuje
    return bool(getattr(access, key, False))


def flags(user) -> dict:
    """Všechny položky najednou – pro menu a šablony."""
    out = {key: can(user, key) for key in FLAGS}
    out["manage"] = manage(user)
    out["restricted"] = scope(user) is not None
    return out


def initial_for(user) -> Access:
    """
    Přístup nového účtu kolegy: zatím žádná oprávnění a – mimo správce – žádný
    sport. Kolega nic nevidí ani neupraví (ani objednávky s kontakty a zdravotními
    údaji), dokud mu správce přístup nepotvrdí v Kolegové → Přístup; editor mu
    tam nabídne šablonu role. Správce má vždy vše.
    """
    forget(user)
    access, _ = Access.objects.update_or_create(
        user=user, defaults={**dict.fromkeys(FLAGS, False), "all_sports": user.role == Role.ADMIN,
                             "configured": False})
    return access


def waiting(user) -> bool:
    """
    Nový kolega, kterému správce ještě nepotvrdil přístup – zatím nesmí nic: nemá
    oprávnění ani žádný sport (tak účet zakládá initial_for). Starší nepotvrzený účet
    se šablonou role (třeba výzkumník: všechny sporty, jen ke čtení) nečeká – běží dál.
    """
    if manage(user):
        return False                 # správce má vždy vše
    access = profile(user)
    return bool(access is not None and not access.configured
                and not any(getattr(access, key) for key in FLAGS)
                and not access.all_sports and not access.sports.exists()
                and not access.teams.exists())


def grant(user, **values) -> Access | None:
    """Nastaví položky přístupu účtu přímo (skripty, testy); vrací záznam."""
    access = profile(user)
    if access is None:
        return None
    for key, value in values.items():
        setattr(access, key, value)
    access.save()
    forget(user)
    return access


def apply_preset(access: Access, role: str) -> None:
    """Vrátí oprávnění na šablonu role; rozsah sportů a týmů nechá."""
    for key, value in preset(role).items():
        setattr(access, key, value)


# --- rozsah dat ---------------------------------------------------------------

@dataclass(frozen=True)
class Scope:
    sports: frozenset | None     # None = všechny sporty
    teams: frozenset             # prázdné = všechny týmy sportů


def scope(user) -> Scope | None:
    """Rozsah dat účtu; None = bez omezení (správce, nebo účet se všemi sporty)."""
    if not is_lab(user) or user.is_superuser or user.role == Role.ADMIN:
        return None
    if hasattr(user, "_access_scope"):
        return user._access_scope
    access = profile(user)
    result = None
    if access is not None:
        sports = None if access.all_sports else frozenset(
            access.sports.values_list("pk", flat=True))
        teams = frozenset(access.teams.values_list("pk", flat=True))
        if sports is not None or teams:
            result = Scope(sports, teams)
    user._access_scope = result
    return result


def families(user) -> set | None:
    """Produkty (kódy), za které účet odpovídá; None = všechny."""
    if not is_lab(user) or user.is_superuser or user.role == Role.ADMIN:
        return None
    access = profile(user)
    if access is None or access.all_families:
        return None
    return set(access.families or [])


def family_allowed(user, family: str) -> bool:
    """Odpovídá účet za produkt (kód)? Správce a účet se všemi produkty vždy."""
    allowed = families(user)
    return allowed is None or family in allowed


# Testy jsou samostatné a produkt je jejich výběr (TestKind.protocols). Test – jeho
# ukazatele, MDC, popisy, import a zdůvodnění – nastavuje správce a metodik, který
# odpovídá za některý produkt, ve kterém test je. Test mimo produkty jen správce
# (a účet se všemi produkty).

def allowed_tests(user) -> set | None:
    """Testy (pk), které účet smí nastavovat; None = všechny."""
    allowed = families(user)
    if allowed is None:
        return None
    from apps.catalog.models import TestKind

    through = TestKind.protocols.through
    return set(through.objects.filter(testkind__code__in=allowed)
               .values_list("protocol_id", flat=True))


def test_allowed(user, protocol) -> bool:
    """Smí účet nastavovat test? Je v některém produktu, za který účet odpovídá."""
    allowed = families(user)
    if allowed is None:
        return True
    if protocol is None or getattr(protocol, "pk", None) is None:
        return False
    return protocol.products.filter(code__in=allowed).exists()


def allowed_metrics(user) -> set | None:
    """Ukazatele (pk), které účet smí nastavovat – měří je test, který smí; None = všechny."""
    tests = allowed_tests(user)
    if tests is None:
        return None
    from apps.catalog.models import ProtocolMetric

    return set(ProtocolMetric.objects.filter(protocol_id__in=tests)
               .values_list("metric_id", flat=True))


def metric_allowed(user, metric) -> bool:
    """Smí účet nastavovat ukazatel (MDC, popis)? Měří ho test, který účet nastavuje."""
    if families(user) is None:
        return True
    if metric is None or getattr(metric, "pk", None) is None:
        return False
    return metric.pk in allowed_metrics(user)


def sport_allowed(user, sport_id) -> bool:
    """
    Smí účet nastavovat normu, pravidlo nebo baterii tohoto sportu? Záznam
    napříč sporty (bez sportu) jen účet bez omezení rozsahu.
    """
    sc = scope(user)
    if sc is None:
        return True
    if sport_id is None:
        return False
    return sc.sports is None or sport_id in sc.sports


def may_add_sport(user) -> bool:
    """Nový sport zakládá jen účet se všemi sporty – jinak by ho sám neviděl."""
    return can(user, "settings_sports") and scope(user) is None


def scope_text(user) -> str:
    """„Florbal, Hokej · jen Ženy A“ pro účet s omezeným rozsahem; jinak prázdné."""
    sc = scope(user)
    if sc is None:
        return ""
    from apps.subjects.models import Sport, Team

    parts = []
    if sc.sports is not None:
        names = list(Sport.objects.filter(pk__in=sc.sports).order_by("name")
                     .values_list("name", flat=True))
        parts.append(", ".join(names) if names else "žádný sport")
    else:
        parts.append("všechny sporty")
    if sc.teams:
        parts.append("jen " + ", ".join(Team.objects.filter(pk__in=sc.teams).order_by("name")
                                        .values_list("name", flat=True)))
    return " · ".join(parts)


class Responsibility:
    """
    Kdo (metodik) odpovídá za který sport a produkt – jedna pravda pro stránky Zaměření
    a baterie, Testy, Produkty, Kdo za co odpovídá a pro postupy metodiky.

    Za produkt odpovídá metodik s nastavením testů, za sport metodik s nastavením
    sportů (v rozsahu svého přístupu). Účet bez záznamu přístupu má šablonu role –
    metodik všechny sporty i produkty. Správce smí vše, mezi odpovědnými se neuvádí.
    (V kódu se produkt kvůli historii jmenuje „family“ – kód produktu, TestKind.)
    """

    def __init__(self, organization):
        from .models import User

        self.by_sport: dict = {}
        self.all_sports: list[str] = []
        self.by_family: dict = {}
        self.all_families: list[str] = []
        self._sport_ids: dict = {}                # totéž podle účtů (kdo je „já“)
        self._all_sport_ids: set = set()
        self._family_ids: dict = {}
        self._all_family_ids: set = set()
        preset_ = PRESETS[Role.METHODOLOGIST]
        users = (User.objects.filter(organization=organization, role=Role.METHODOLOGIST,
                                     is_active=True)
                 .select_related("access").prefetch_related("access__sports")
                 .order_by("last_name", "first_name", "username"))
        for user in users:
            access = getattr(user, "access", None)
            name = user.get_full_name() or user.get_username()
            sports_ok = access.settings_sports if access is not None else preset_["settings_sports"]
            tests_ok = access.settings_tests if access is not None else preset_["settings_tests"]
            if sports_ok:
                if access is None or access.all_sports:
                    self.all_sports.append(name)
                    self._all_sport_ids.add(user.pk)
                else:
                    for sport in access.sports.all():
                        self.by_sport.setdefault(sport.pk, []).append(name)
                        self._sport_ids.setdefault(sport.pk, set()).add(user.pk)
            if tests_ok:
                if access is None or access.all_families:
                    self.all_families.append(name)
                    self._all_family_ids.add(user.pk)
                else:
                    for family in access.families or []:
                        self.by_family.setdefault(family, []).append(name)
                        self._family_ids.setdefault(family, set()).add(user.pk)

    def for_sport(self, sport_id) -> list[str]:
        return self.all_sports + self.by_sport.get(sport_id, [])

    def for_family(self, family: str) -> list[str]:
        return self.all_families + self.by_family.get(family, [])

    def for_products(self, codes) -> list[str]:
        """Kdo nastavuje test: metodici odpovědní za některý z produktů (kódy), bez opakování."""
        names = list(self.all_families)
        for code in codes:
            names += [n for n in self.by_family.get(code, []) if n not in names]
        return names

    @property
    def active(self) -> bool:
        """Odpovídá vůbec některý metodik za něco? (Bez metodiků nastavuje všechno správce.)"""
        return bool(self.all_sports or self.by_sport or self.all_families or self.by_family)

    def sport_is_mine(self, user, sport_id) -> bool:
        """Odpovídá přihlášený metodik za sport? (podle účtu, ne jména)"""
        return user.pk in self._all_sport_ids or user.pk in self._sport_ids.get(sport_id, ())

    def family_is_mine(self, user, family: str) -> bool:
        """Odpovídá přihlášený metodik za produkt?"""
        return user.pk in self._all_family_ids or user.pk in self._family_ids.get(family, ())


def scope_queryset(model, qs, user):
    """
    Omezí dotaz na rozsah účtu. Klient podle sportu a týmu, tabulky s
    klientem přes něj, sport a tým samy, tabulky se sportem podle sportu.
    Náhled importu nese jména ze souboru, proto účet s rozsahem vidí jen
    importy, které nahrál sám.
    """
    sc = scope(user)
    if sc is None:
        return qs
    name = model._meta.model_name
    fields = {f.name for f in model._meta.fields}

    def subject_q(prefix: str = "") -> Q:
        q = Q()
        if sc.sports is not None:
            q &= Q(**{f"{prefix}sport_id__in": sc.sports})
        if sc.teams:
            q &= Q(**{f"{prefix}team_id__in": sc.teams})
        return q

    if name == "subject":
        return qs.filter(subject_q())
    if "subject" in fields:
        return qs.filter(subject_q("subject__"))
    if name == "sport":
        return qs.filter(pk__in=sc.sports) if sc.sports is not None else qs
    if name == "team":
        q = Q(pk__in=sc.teams) if sc.teams else Q()
        if sc.sports is not None:
            q &= Q(sport_id__in=sc.sports)
        return qs.filter(q)
    if "sport" in fields:
        return qs.filter(sport_id__in=sc.sports) if sc.sports is not None else qs
    if name == "importbatch":
        return qs.filter(uploaded_by=user)
    return qs


def sees_subject(user, subject) -> bool:
    """Je klient v rozsahu účtu? (Portálové role řeší apps.subjects.access.)"""
    sc = scope(user)
    if sc is None:
        return True
    if sc.sports is not None and subject.sport_id not in sc.sports:
        return False
    return not sc.teams or subject.team_id in sc.teams


# Smazaný tým: prázdný výběr týmů znamená všechny klienty sportů účtu, takže kdo byl omezený
# jen na smazaný tým, by po smazání viděl všechny. Místo toho nevidí nikoho, dokud mu správce
# přístup znovu nenastaví. Signály, protože týmy maže nastavení, smazání sportu i administrace.

def before_team_delete(sender, instance, **kwargs) -> None:
    """Které účty mají tým ve výběru – po smazání už to vazba neřekne."""
    instance.limited_accounts = list(Access.objects.filter(teams=instance)
                                     .values_list("pk", flat=True))


def after_team_delete(sender, instance, **kwargs) -> None:
    """Účtům, kterým nezbyl žádný tým, zavře rozsah; ``cut_off_accounts`` = kterých se to týká."""
    instance.cut_off_accounts = []
    for access in (Access.objects.filter(pk__in=instance.limited_accounts, teams__isnull=True)
                   .select_related("user")):
        access.all_sports = False
        access.configured = False
        access.save(update_fields=["all_sports", "configured", "updated_at"])
        access.sports.clear()
        instance.cut_off_accounts.append(access.user)


# --- popis pro stránky --------------------------------------------------------

def summary(user) -> str:
    """Jedna řádka do seznamu kolegů: rozsah, jména a hlavní oprávnění."""
    if manage(user):
        return "vše (správce)"
    access = profile(user)
    if access is None:
        return ""
    parts = []
    if access.all_sports:
        parts.append("všechny sporty")
    else:
        names = list(access.sports.values_list("name", flat=True))
        parts.append(", ".join(names) if names else "žádný sport")
    teams = list(access.teams.values_list("name", flat=True))
    if teams:
        parts.append("jen " + ", ".join(teams))
    parts.append("jména" if access.names else "bez jmen")
    rights = [SHORT[key] for key in FLAGS if key != "names" and getattr(access, key)]
    parts.append(", ".join(rights) if rights else "jen čtení")
    return " · ".join(parts)


def unconfigured(organization) -> list:
    """Aktivní účty kolegů, jejichž přístup správce ještě nepotvrdil."""
    from .models import User

    users = (User.objects.filter(organization=organization, is_active=True,
                                 role__in=SCOPED_ROLES, is_superuser=False)
             .select_related("access").order_by("last_name", "username"))
    return [u for u in users if not getattr(getattr(u, "access", None), "configured", False)]


def require(key: str):
    """Dekorátor pohledu: bez oprávnění stránka „odepřeno“ (403)."""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not can(request.user, key):
                return render(request, "core/odepreno.html", {"duvod": reason(key)}, status=403)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


# --- panel přístupů (Kolegové → Přístup) ---------------------------------------------------
# Editor řadí oprávnění podle oblastí práce, ne podle „vidí / smí“. Jména patří k rozsahu
# dat; genetika má navíc oblasti (genové karty a garance), které se ukládají u oblastí.
AREAS = [
    ("sportovci", "Klienti a měření",
     "Co účet dělá s klienty v rozsahu: měření, údaje a souhlasy, lékařská vyšetření.",
     ["measure", "subjects_edit", "exams"]),
    ("zpravy", "Zprávy", "Příprava zpráv a jejich vydání klientovi, trenérovi nebo lékaři.",
     ["reports_draft", "reports_release"]),
    ("genetika", "Genetika",
     "Klienti genetiky: souhlas, výsledky a zprávy. Texty genů čte každý v laboratoři; "
     "potvrzuje je garant, navrhnout je smí správce a metodik v oblastech, které mu tady určíte.",
     ["genetics"]),
    ("objednavky", "Objednávky klientů",
     "Žádosti o testování z veřejného formuláře – kontakty a zdravotní údaje klientů.",
     ["bookings"]),
    ("nastaveni", "Metodika testování a data",
     "Zaměření, baterie, normy a pravidla pro sporty a zaměření v rozsahu; produkty, testy "
     "a MDC pro vybrané produkty; knihovna článků; exporty dat.",
     ["settings_sports", "settings_tests", "articles", "exports"]),
]

# Co patří jen roli Správce – v editoru se nezapíná, jen se ukáže.
ADMIN_ONLY = [
    "Kolegové a jejich přístupy", "Pracoviště a týmy", "Provoz a zálohy",
    "Přenos nastavení a kopie aplikace", "Klíče a jazykový model",
    "Interní reference: zapnutí, z koho se počítají (souhlasy), minimum pracoviště, obecná pravidla",
    "Genetika: kdo za geny odpovídá, geny z Wordu, měření ve zprávě pro lékaře, zakázané věty",
    "Vyřazení genové karty", "Připomínky kolegů",
]

# Sloupce tabulky Kolegové: oblast, nadpis a co v buňce stojí, když účet v oblasti nic nesmí.
COLUMNS = [
    ("sportovci", "Klienti a měření", "jen čte"),
    ("zpravy", "Zprávy", "jen čte"),
    ("genetika", "Genetika", "jen čte texty genů"),
    ("objednavky", "Objednávky", "nevidí"),
    ("nastaveni", "Nastavení a data", "jen čte"),
]
ROLE_SHORT = {Role.ADMIN: "správce", Role.LAB: "laborant", Role.METHODOLOGIST: "metodik",
              Role.RESEARCHER: "výzkumník", Role.COACH: "trenér"}

HISTORY_LABELS = {**LABELS, "all_sports": "Všechny sporty", "all_families": "Všechny produkty",
                  "role": "Role", "sporty": "Sporty", "tymy": "Týmy", "garant": "Garant oblastí",
                  "karty": "Geny – smí navrhovat texty", "akce": "Akce",
                  "druhy_testu": "Produkty", "produkty": "Produkty", "zmena": "Změna"}


def overview(user, *, domain_names: dict | None = None) -> dict:
    """
    Jeden řádek tabulky Kolegové: rozsah a oprávnění po oblastech, jako krátké štítky.
    ``domain_names`` = {pk: název} pro garanci a karty (jinak se načtou).
    """
    from .models import Role

    if user.role == Role.COACH:
        return {"portal": "portál trenéra – vidí jen klienty, kteří mu sdílení potvrdí"}
    if manage(user):
        return {"admin": True,
                "garant": list(user.guaranteed_domains.values_list("name", flat=True))}
    prof = profile(user)
    if prof is None:
        return {}
    waiting_now = waiting(user)
    sports = list(prof.sports.values_list("name", flat=True))
    teams = list(prof.teams.values_list("name", flat=True))
    if waiting_now:
        rozsah = "zatím nic – čeká na potvrzení"
    elif prof.all_sports:
        rozsah = "všechny sporty"
    else:
        rozsah = ", ".join(sports) if sports else "žádný sport"
    if teams and not waiting_now:
        rozsah += " · jen " + ", ".join(teams)

    def on(*keys):
        return [SHORT[k] for k in keys if getattr(prof, k)]

    guarantor = list(user.guaranteed_domains.values_list("name", flat=True))
    cards = (list(user.card_domains.values_list("name", flat=True))
             if user.role == Role.METHODOLOGIST else [])
    genetics = on("genetics")
    if cards:
        genetics.append("navrhuje: " + ", ".join(cards))
    if guarantor:
        genetics.append("garant: " + ", ".join(guarantor))
    return {
        "rozsah": rozsah, "jmena": bool(prof.names) and not waiting_now, "waiting": waiting_now,
        "sportovci": on("measure", "subjects_edit", "exams"),
        "zpravy": on("reports_draft", "reports_release"),
        "genetika": genetics,
        "objednavky": on("bookings"),
        "nastaveni": on("settings_sports", "settings_tests", "articles", "exports"),
    }


def history(target, limit: int = 8) -> list[dict]:
    """Poslední změny přístupu účtu z auditu: kdy, kdo a co se změnilo (čitelně)."""
    from .models import AuditLog

    rows = (AuditLog.objects.filter(object_type=target.__class__.__name__,
                                    object_id=str(target.pk), detail__nastaveni="pristup")
            .select_related("user").order_by("-timestamp")[:limit])
    out = []
    for row in rows:
        parts = []
        for key, value in (row.detail or {}).items():
            if key in ("kolega", "nastaveni"):
                continue
            label = HISTORY_LABELS.get(key, key)
            if isinstance(value, bool):
                parts.append(f"{label}: {'zapnuto' if value else 'vypnuto'}")
            elif isinstance(value, list):
                parts.append(f"{label}: {', '.join(map(str, value)) or '—'}")
            else:
                parts.append(f"{label}: {value}")
        who = (row.user.get_full_name() or row.user.get_username()) if row.user else "systém"
        out.append({"kdy": row.timestamp, "kdo": who, "co": "; ".join(parts) or "uloženo beze změny"})
    return out
