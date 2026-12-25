"""
Přístup účtů laboratoře: kdo na co vidí a co smí.

Jediné místo, kde se rozhoduje. Role (správce, laborant, metodik,
výzkumník) je šablona výchozích hodnot; správce položky upraví u kolegy
v Nastavení → Kolegové (apps/core/colleague_form.py). Dvě nezávislé věci:

* koho a co vidí – všechny klienty, nebo klienty vybraných sportů, produktů
  a týmů (výběry se sčítají), jejich jména, genetiku, lékařská vyšetření, objednávky;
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

# Oprávnění účtu ve formuláři kolegy („Upřesnit, co smí“): nadpis a (klíč, co smí, upřesnění).
# Jména klientů patří k otázce, které klienty uvidí.
DETAILS = (
    ("Klienti a měření", (
        ("measure", "Zadávat měření a nahrávat soubory", "i režim u přístroje"),
        ("subjects_edit", "Zakládat a upravovat klienty",
         "i souhlasy, pozvánky do portálu, plán a cíle"),
        ("exams", "Vidět lékařská vyšetření", "i omezení zátěže"),
        ("bookings", "Vyřizovat objednávky", "i s kontakty a zdravotními údaji"),
    )),
    ("Zprávy a genetika", (
        ("reports_draft", "Připravovat zprávy", ""),
        ("reports_release", "Vydávat zprávy", "kdo vydává, ten i připravuje"),
        ("genetics", "Vidět genetické výsledky", "texty genů čte každý"),
    )),
    ("Nastavení a data", (
        ("settings_tests", "Nastavovat produkty a testy", "jen produkty, za které odpovídá"),
        ("settings_sports", "Nastavovat sporty",
         "normy, pravidla, dotazníky a interní reference sportů, které vidí"),
        ("articles", "Upravovat knihovnu článků", "číst může každý"),
        ("exports", "Stahovat data do tabulek", "týmový přehled a výzkumný export"),
    )),
)
FLAGS = ("names", *(key for _, items in DETAILS for key, _, _ in items))
LABELS = {"names": "Jména klientů",
          **{key: label for _, items in DETAILS for key, label, _ in items}}
# Výzkumník nic nemění (hlídá middleware) – nastavuje se mu jen to, co jde číst navíc.
READER_FLAGS = ("names", "exams", "bookings", "genetics", "exports")
ROLE_NAMES = {Role.ADMIN: "Správce", Role.LAB: "Laborant", Role.METHODOLOGIST: "Metodik",
              Role.RESEARCHER: "Výzkumník", Role.COACH: "Trenér"}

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
HINT = " Přístup nastavuje správce v Nastavení → Kolegové."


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
            # dokud mu ho správce v laboratoři nenastaví (Nastavení → Kolegové).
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
    údaji), dokud správce neodpoví, co bude dělat a které klienty uvidí (Nastavení →
    Kolegové). Správce má vždy vše.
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
                and not access.all_sports and scope_of(access).empty)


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
    """
    Koho účet vidí: klienty vybraných sportů, k nim klienty vybraných produktů (ať mají sport
    jakýkoli, nebo žádný) a klienty vybraných týmů. Výběry se sčítají – smazaný sport, produkt
    nebo tým tak rozsah vždy jen zmenší, nikdy neotevře.
    """
    sports: frozenset                        # celé sporty
    teams: frozenset                         # jednotlivé týmy (i jiných sportů)
    team_sports: frozenset = frozenset()     # sporty těch týmů – výběry a nastavení sportu
    products: frozenset = frozenset()        # klienti, kteří mají tyhle produkty na kartě

    @property
    def known_sports(self) -> frozenset:
        return self.sports | self.team_sports

    @property
    def empty(self) -> bool:
        return not (self.sports or self.teams or self.products)


def scope_of(access: Access) -> Scope | None:
    """Rozsah podle záznamu přístupu; None = všichni klienti."""
    if access.all_sports:
        return None
    teams = dict(access.teams.values_list("pk", "sport_id"))
    return Scope(frozenset(access.sports.values_list("pk", flat=True)), frozenset(teams),
                 frozenset(teams.values()),
                 frozenset(access.client_products.values_list("pk", flat=True)))


def scope(user) -> Scope | None:
    """Rozsah dat účtu; None = bez omezení (správce, nebo účet se všemi klienty)."""
    if not is_lab(user) or user.is_superuser or user.role == Role.ADMIN:
        return None
    if hasattr(user, "_access_scope"):
        return user._access_scope
    access = profile(user)
    result = scope_of(access) if access is not None else None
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
    return sport_id is not None and sport_id in sc.known_sports


def may_add_sport(user) -> bool:
    """Nový sport zakládá jen účet se všemi sporty – jinak by ho sám neviděl."""
    return can(user, "settings_sports") and scope(user) is None


def scope_text(user) -> str:
    """„Florbal, produkt Force plate, tým Ženy A“ pro účet s výběrem klientů; jinak prázdné."""
    sc = scope(user)
    if sc is None:
        return ""
    from apps.catalog.models import TestKind
    from apps.subjects.models import Sport, Team

    return scope_names(Sport.objects.filter(pk__in=sc.sports),
                       Team.objects.filter(pk__in=sc.teams),
                       TestKind.objects.filter(pk__in=sc.products)) or "žádný klient"


def scope_names(sports, teams, products=()) -> str:
    """Vybrané sporty, produkty a týmy: „Florbal, Hokej, produkt Force plate, tým Ženy A“."""
    return ", ".join(sorted(s.name for s in sports)
                     + [f"produkt {name}" for name in sorted(k.name for k in products)]
                     + [f"tým {name}" for name in sorted(t.name for t in teams)])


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
                 .select_related("access")
                 .prefetch_related("access__sports", "access__teams")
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
                    # i sport vybraného týmu: metodik týmu nastavuje hodnoty jeho sportu
                    for sport_id in dict.fromkeys(
                            [s.pk for s in access.sports.all()]
                            + [t.sport_id for t in access.teams.all()]):
                        self.by_sport.setdefault(sport_id, []).append(name)
                        self._sport_ids.setdefault(sport_id, set()).add(user.pk)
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


def subject_q(sc: Scope, prefix: str = "") -> Q:
    """Podmínka na klienty rozsahu: celý sport, vybraný tým, nebo vybraný produkt."""
    return clients_q(sc.sports, sc.teams, sc.products, prefix)


def clients_q(sports, teams, products, prefix: str = "") -> Q:
    """Klienti sportů, týmů a produktů dohromady (``prefix`` = cesta ke klientovi)."""
    q = Q(**{f"{prefix}sport_id__in": sports}) | Q(**{f"{prefix}team_id__in": teams})
    if products:
        from apps.subjects.models import Subject

        # poddotaz, ne spojení tabulek: klient se dvěma produkty by byl v seznamu dvakrát
        having = Subject.products.through.objects.filter(testkind__in=products)
        q |= Q(**{f"{prefix}pk__in": having.values("subject_id")})
    return q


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

    if name == "subject":
        return qs.filter(subject_q(sc))
    if "subject" in fields:
        return qs.filter(subject_q(sc, "subject__"))
    if name == "sport":
        return qs.filter(pk__in=sc.known_sports)
    if name == "team":
        return qs.filter(Q(pk__in=sc.teams) | Q(sport_id__in=sc.sports))
    if "sport" in fields:
        return qs.filter(sport_id__in=sc.known_sports)
    if name == "importbatch":
        return qs.filter(uploaded_by=user)
    return qs


def sees_subject(user, subject) -> bool:
    """Je klient v rozsahu účtu? (Portálové role řeší apps.subjects.access.)"""
    sc = scope(user)
    if sc is None or subject.sport_id in sc.sports or subject.team_id in sc.teams:
        return True
    return bool(sc.products) and subject.products.filter(pk__in=sc.products).exists()


def would_see(user, *, sport=None, team=None, products=()) -> bool:
    """Viděl by účet klienta s tímhle sportem, týmem a produkty? (než ho založí nebo upraví)"""
    sc = scope(user)
    return (sc is None or (sport is not None and sport.pk in sc.sports)
            or (team is not None and team.pk in sc.teams)
            or any(kind.pk in sc.products for kind in products))


def left_without_clients(limited) -> list:
    """
    Po smazání sportu, produktu nebo týmu: účty (z těch, které ho měly vybraný), kterým
    z výběru nikdo nezbyl. Nevidí žádného klienta a správce o nich musí znovu rozhodnout.
    """
    out = []
    for access in (Access.objects.filter(pk__in=[a.pk for a in limited], all_sports=False,
                                         sports__isnull=True, teams__isnull=True,
                                         client_products__isnull=True)
                   .select_related("user")):
        access.configured = False
        access.save(update_fields=["configured", "updated_at"])
        out.append(access.user)
    return out


def _scoped_accounts(organization):
    """Účty, jejichž přístup se nastavuje (bez správců a portálu)."""
    from .models import User

    return (User.objects.filter(organization=organization, is_active=True,
                                role__in=SCOPED_ROLES, is_superuser=False)
            .select_related("access").prefetch_related(
                "access__sports", "access__teams", "access__client_products")
            .order_by("last_name", "first_name", "username"))


# --- popis pro stránky --------------------------------------------------------

def clients_line(access: Access) -> str:
    """„všichni klienti se jmény“, „lední hokej, tým U16, bez jmen“, „žádný klient“."""
    names = "se jmény" if access.names else "bez jmen"
    if access.all_sports:
        return f"všichni klienti {names}"
    chosen = chosen_text(access.sports.all(), access.teams.all(), access.client_products.all())
    return f"{chosen}, {names}" if chosen else "žádný klient"


def chosen_text(sports, teams, products=()) -> str:
    """Vybraní klienti uvnitř věty: „lední hokej, tenis, produkt Zátěžový test, tým U16“."""
    from .cestina import maly_zacatek

    return ", ".join(sorted(maly_zacatek(s.name) for s in sports)
                     + [f"produkt {name}" for name in sorted(k.name for k in products)]
                     + [f"tým {name}" for name in sorted(t.name for t in teams)])


def products_line(access: Access, names: dict | None = None) -> str:
    """„odpovídá za všechny produkty“ – jen u účtu, který testy nastavuje."""
    if not access.settings_tests:
        return ""
    if access.all_families:
        return "odpovídá za všechny produkty"
    if names is None:
        from apps.catalog.models import TestKind

        names = dict(TestKind.choices())
    mine = [names[code] for code in access.families or [] if code in names]
    if not mine:
        return "zatím neodpovídá za žádný produkt"
    rest = len(mine) - 3
    return "odpovídá za " + ", ".join(mine[:3]) + (f" a další ({rest})" if rest > 0 else "")


def line(user, *, products: dict | None = None) -> str:
    """Kdo to je a koho vidí, na jeden řádek: „Laborant · lední hokej, se jmény“."""
    parts = [ROLE_NAMES.get(user.role, user.get_role_display())]
    if user.role == Role.COACH:
        return f"{parts[0]} · jen klienti, kteří to dovolí"
    if manage(user):
        parts.append("může všechno")
    elif (access := profile(user)) is not None:
        parts += [clients_line(access), products_line(access, products)]
    if user.guaranteed_domains.all():
        parts.append("garant genů")
    return " · ".join(part for part in parts if part)


def unconfigured(organization) -> list:
    """Aktivní účty kolegů, jejichž přístup správce ještě nepotvrdil."""
    return [u for u in _scoped_accounts(organization)
            if not getattr(getattr(u, "access", None), "configured", False)]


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


# --- historie změn ----------------------------------------------------------------------------

HISTORY_LABELS = {**LABELS, "all_sports": "Všichni klienti", "all_families": "Všechny produkty",
                  "role": "Role", "sporty": "Sporty", "tymy": "Týmy",
                  "klienti_produktu": "Klienti produktů", "garant": "Garant genů",
                  "karty": "Geny, u kterých smí navrhovat texty", "akce": "Akce",
                  "smi": "Smí", "udaje": "Údaje",
                  "druhy_testu": "Produkty", "produkty": "Produkty", "zmena": "Změna"}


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
