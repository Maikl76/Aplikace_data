"""
Hlídání rolí v samotné aplikaci.

Administrace Djanga si oprávnění hlídá sama; obrazovky aplikace dřív
rozhodovaly jen o tom, kdo vidí jména. Role Trenér a Klient mají mít
vlastní omezený pohled (jen můj tým, jen moje výsledky), který ještě není
– takový účet by viděl všechny klienty pracoviště. Dokud pohled není,
aplikace mu přihlášení odmítne. Výzkumník má „jen čtení“: každý pokus
něco uložit se odmítne tady, na jednom místě, ne v každém pohledu zvlášť.
"""

import re

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.views.defaults import page_not_found

from .models import Role

NOT_READY = ()          # role, jejichž pohled ještě není hotový (dnes žádná)
READ_ONLY = (Role.RESEARCHER,)
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# Odhlášení musí jít vždy; administrace si oprávnění hlídá sama.
# Dotaz asistentce nic na datech pracoviště nemění – smí ho položit i výzkumník;
# stejně tak na ni smí mluvit (hlas nic neukládá) a napsat správci připomínku.
WRITE_ALLOWED_PREFIXES = ("/ucet/", "/admin/", "/asistentka/dotaz/", "/asistentka/hodnoceni/",
                          "/asistentka/hlas/", "/pripominky/nova/")
# Portálové role se pohybují jen ve svém portálu; obrazovky laboratoře
# jsou pro ně neviditelné (jinak by scoping ukázal celé pracoviště).
PORTAL_HOME = {Role.ATHLETE: "portal_home", Role.COACH: "coach_home"}
PORTAL_PREFIXES = {
    Role.ATHLETE: ("/muj/", "/ucet/", "/d/", "/objednavka/", "/o-aplikaci/", "/zdravi/",
                   "/pripominky/nova/"),
    Role.COACH: ("/trener/", "/muj/ucet/", "/ucet/", "/objednavka/", "/o-aplikaci/", "/zdravi/",
                 "/pripominky/nova/"),
}

NOT_READY_MESSAGE = ("Tento typ účtu zatím není v provozu. Přihlaste se účtem laboranta, "
                     "nebo požádejte správce.")

# Celé sekce a zapisující akce podle přístupu účtu (apps.core.access): vzor
# adresy, metody (None = všechny, WRITE = jen zapisující) a klíč oprávnění.
# První shoda rozhoduje; správce projde vždy.
WRITE = ("POST", "PUT", "PATCH", "DELETE")
SECTION_RULES = [
    # genové karty (znalostní báze) vidí každý v laboratoři; klienty a jejich výsledky jen s genetikou
    (r"^/genetika/(klienti|klient|sportovec)/", None, "genetics"),
    (r"^/objednavky/", None, "bookings"),
    # přístroje a vysvětlení neznámého souboru je nastavení testů, ne import dat
    (r"^/import/pristroje/", None, "settings_tests"),
    (r"^/import/", None, "measure"),
    (r"^/kolegove/", None, "manage"),
    (r"^/nastaveni/(pracoviste|dalsi|prenos|provoz)/", None, "manage"),
    (r"^/pripominky/$", None, "manage"),
    # nastavení genetiky pro celé pracoviště: oblasti a garanti, panel laboratoře,
    # karty z Wordu, měření ve zprávě – jen správce (genové karty hlídají pohledy po oblastech)
    (r"^/genetika/nastaveni/", None, "manage"),
    (r"^/zpravy/ai/", None, "manage"),
    # přehled dotazů asistentce (anonymní) vidí jen správce
    (r"^/asistentka/dotazy/", None, "manage"),
    # nastavení testování: číst může každý v laboratoři, měnit jen s oprávněním
    # MDC, SWC, normy a pravidla: o svých ukazatelích rozhoduje metodik produktu, hodnotu pro
    # sport upřesní i metodik toho sportu – rozhoduje pohled (apps.catalog.thresholds,
    # apps.catalog.norms: may_decide, apps.rules.rights), navrhnout hodnotu smí „nastavení
    # testů nebo sportů“.
    # Popisy pro klienta: rozhoduje pohled po řádcích (metodik testů pro své produkty,
    # metodik sportu pro testy v balíčcích svých sportů) – apps.catalog.settings_views
    (r"^/nastaveni/import/", WRITE, "settings_tests"),
    # nároky sportu: metodik sportu (sport v rozsahu účtu hlídá pohled – apps.catalog.demands)
    (r"^/nastaveni/(dotazniky|reference|naroky)/", WRITE, "settings_sports"),
    # hodnocení sportu: číst může každý v laboratoři; návrhy z knihovny spouští metodik sportu
    (r"^/nastaveni/hodnoceni/", WRITE, "settings_sports"),
    # šablony zpráv: produkt metodik produktu (nastavení testů), sport metodik sportu,
    # obecnou účet se všemi sporty (rozhoduje pohled)
    (r"^/nastaveni/sablony-zprav/[^/]+/[^/]+/p-", WRITE, "settings_tests"),
    (r"^/nastaveni/sablony-zprav/", WRITE, "settings_sports"),
    # čtyři otázky u výsledku: rozhoduje metodik produktu, hlídá pohled (thresholds.may_decide)
    (r"^/sporty/vysledky/", WRITE, "settings_tests"),
    # produkty a testy: metodik testů (za který produkt odpovídá, hlídá pohled)
    (r"^/sporty/(testy|produkty)/", WRITE, "settings_tests"),
    (r"^/sporty/", WRITE, "settings_sports"),
    (r"^/klienti/\d+/vysetreni/", None, "exams"),
    (r"^/klienti/\d+/dnes/", WRITE, "measure"),
    (r"^/klienti/", WRITE, "subjects_edit"),
    (r"^/tym/vychozi/", WRITE, "subjects_edit"),
    (r"^/mereni/\d+/doporuceni-minule/", WRITE, "reports_draft"),
    (r"^/mereni/", WRITE, "measure"),
    (r"^/testovani/", WRITE, "measure"),
    (r"^/zpravy/\d+/(vydat|predat|upozornit|nova-verze|stahnout-z-obehu)/", WRITE,
     "reports_release"),
    (r"^/zpravy/tymove/\d+/(vydat|stahnout-z-obehu)/", WRITE, "reports_release"),
    (r"^/zpravy/", WRITE, "reports_draft"),
    # poznatky z článků schvaluje metodik sportu, obecné metodik produktů (i bez úprav knihovny
    # článků); kdo o kterém rozhoduje, hlídá pohled (apps.evidence.insights.may_decide)
    (r"^/clanky/poznatky/", WRITE, None),
    # zdůvodnění metodiky schvaluje metodik odpovědný za produkt testu (i bez úprav knihovny);
    # o kterém testu rozhoduje, hlídá pohled (apps.evidence.justifications.may_decide)
    (r"^/clanky/zduvodneni/", WRITE, "settings_tests"),
    (r"^/clanky/", WRITE, "articles"),
]
_COMPILED = [(re.compile(pattern), methods, key) for pattern, methods, key in SECTION_RULES]


def section_rule(path: str, method: str) -> str | None:
    """Klíč oprávnění, které adresa vyžaduje; None = nic zvláštního."""
    for pattern, methods, key in _COMPILED:
        if pattern.match(path) and (methods is None or method in methods):
            return key
    return None


class ModuleMiddleware:
    """
    Stránka části, kterou pracoviště vypnulo (Nastavení → Pracoviště), se neotevře – místo
    ní věta, kde se zapíná (apps/core/modules.py).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import modules

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            part = modules.for_path(request.path)
            if part is not None and modules.off_for(user, part.key):
                return render(request, "core/vypnuto.html", {"cast": part}, status=404)
        return self.get_response(request)


class MissingRecordMiddleware:
    """
    Číslo záznamu z formuláře nebo adresy je prázdné či nesmyslné (výběr bez volby, podvržené
    pole): takový záznam není – stránka „tu není“, ne pád aplikace.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, ValueError) and "expected a number but got" in str(exception):
            return page_not_found(request, exception)
        return None


def write_rules(user) -> list[tuple[str, str]]:
    """
    Kam účet nesmí nic uložit: [(vzor adresy, důvod – prázdný = smí)], rozhoduje první shoda.
    Pro static/js/pristup.js, které takové tlačítko vůbec neukáže; hlídá to RoleAccessMiddleware.
    """
    from . import access

    if user.role in READ_ONLY:
        return [*((f"^{prefix}", "") for prefix in WRITE_ALLOWED_PREFIXES),
                ("^/", "Účet jen ke čtení.")]
    return [(pattern, "" if key is None or access.can(user, key) else access.reason(key))
            for pattern, methods, key in SECTION_RULES if methods is None or "POST" in methods]


class RoleAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not user.is_superuser:
            if user.role in NOT_READY:
                logout(request)
                messages.warning(request, NOT_READY_MESSAGE)
                return redirect("login")
            if (user.role in READ_ONLY and request.method not in SAFE_METHODS
                    and not request.path.startswith(WRITE_ALLOWED_PREFIXES)):
                return render(request, "core/jen_cteni.html", status=403)
            if (user.role in PORTAL_HOME and not request.path.startswith("/static/")
                    and not request.path.startswith(PORTAL_PREFIXES[user.role])):
                return redirect(PORTAL_HOME[user.role])
            if user.role != Role.ADMIN and user.role not in PORTAL_HOME:
                from . import access

                key = section_rule(request.path, request.method)
                if key is not None and not access.can(user, key):
                    return render(request, "core/odepreno.html", {"duvod": access.reason(key)},
                                  status=403)
        return self.get_response(request)


class EntranceMiddleware:
    """
    Vnější vchod a druhý krok přihlášení (apps/core/entrance.py, apps/core/two_factor.py).

    Na vnějším vchodu obslouží jen povolené adresy; všechno ostatní končí stránkou „jen
    z laboratoře“ – přihlášenému i nepřihlášenému a bez ohledu na roli. Kde se chce kód
    z telefonu, nepustí dál přihlášení, které kódem neprošlo: takový účet si smí kód jen
    nastavit (kde to jde), jinak je odhlášen.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import entrance, two_factor

        outer = entrance.is_outer()
        path = request.path_info           # přesně to, podle čeho se vybírá stránka
        if outer and not entrance.path_allowed(path):
            return lab_only(request)
        user = getattr(request, "user", None)
        if (user is not None and user.is_authenticated and two_factor.enforced()
                and not two_factor.exempt(user) and not two_factor.verified(request)
                and not path.startswith(two_factor.OPEN_PATHS)):
            if not two_factor.is_set(user) and two_factor.may_set_up_here():
                return redirect("two_factor_setup")
            logout(request)
            messages.warning(request, two_factor.NO_DEVICE_OUTSIDE if outer
                             else "Přihlaste se znovu a zadejte kód z telefonu.")
            return redirect("login")
        if outer and path == "/":
            return redirect("products")
        return self.get_response(request)

    def process_exception(self, request, exception):
        from . import entrance

        if isinstance(exception, entrance.LabOnly):
            return lab_only(request)
        return None


def lab_only(request):
    """Stránka „tohle jde jen z počítačů v laboratoři“ (vnější vchod)."""
    from . import entrance

    if request.headers.get("HX-Request"):
        from django.http import HttpResponse

        return HttpResponse(f'<p class="text-sm" style="color: var(--bad)">'
                            f'{entrance.LAB_ONLY_TEXT}</p>', status=403)
    return render(request, "core/jen_v_laboratori.html", {"duvod": entrance.LAB_ONLY_TEXT},
                  status=403)
