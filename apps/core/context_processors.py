"""Hodnoty dostupné ve všech šablonách."""

from django.conf import settings


def demo_mode(request):
    return {"demo_mode": settings.DEMO_MODE}


def modules(request):
    """Co aplikace ukazuje (apps/core/modules.py): {"moduly": {"mdc": True, …}}."""
    from . import modules as parts

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"moduly": {m.key: True for m in parts.MODULES}}
    return {"moduly": parts.flags(user)}


def entrance(request):
    """Kterým vchodem člověk přišel (apps/core/entrance.py) a zda se nabízí kód z telefonu."""
    from . import entrance as vchod
    from . import two_factor

    values = {"vnejsi_vchod": vchod.is_outer(), "vnejsi_adresa": settings.OUTER_URL,
              "kod_z_telefonu": two_factor.offered()}
    if values["vnejsi_vchod"]:
        from . import access

        # pro static/js/vnejsi-vchod.js: odkazy mimo povolené adresy na stránce zešednou
        values["vnejsi_pravidla"] = {"povolene": list(vchod.ALLOWED_PATHS),
                                     "laborator": list(vchod.LAB_ONLY_PATHS)}
        # Vnější vchod přístupy nezakládá: účet bez záznamu přístupu (nebo nepotvrzený)
        # tu nesmí nic – ať to stránka řekne, místo aby jen odmítala.
        user = getattr(request, "user", None)
        values["vnejsi_bez_pristupu"] = bool(
            access.is_lab(user) and not access.manage(user)
            and (access.profile(user) is None or access.waiting(user)))
    return values


# Přístroje a Jak zpráva vypadá patří do dvou sekcí
SHARED_PATHS = ("/import/pristroje/", "/nastaveni/import/", "/nastaveni/sablony-zprav/")


def section(request):
    """
    ``v_metodice`` u stránek ze ``SHARED_PATHS``: lišta, menu i zpět jsou ze sekce, ze které se
    přišlo (pamatuje si ji přihlášení). Kdo Import nemá, a zvenku každý, je v Metodice.
    """
    from . import access
    from . import entrance as vchod

    user, path = getattr(request, "user", None), request.path
    if not user or not user.is_authenticated:
        return {}
    if path.startswith(SHARED_PATHS):
        return {"v_metodice": vchod.is_outer() or request.session.get("v_metodice", False) or (
            path.startswith("/import/") and not access.can(user, "measure"))}
    if path.startswith(("/sporty/", "/nastaveni/metodika/", "/import/", "/zpravy/")):
        here = not path.startswith(("/import/", "/zpravy/"))
        if request.session.get("v_metodice", False) != here:
            request.session["v_metodice"] = here
    return {}


def read_only(request):
    """Výzkumník jen čte – stránky to řeknou předem, ne až po pokusu uložit."""
    from .middleware import PORTAL_HOME, READ_ONLY

    user = getattr(request, "user", None)
    logged = bool(user and user.is_authenticated and not user.is_superuser)
    return {"read_only": logged and user.role in READ_ONLY,
            # portál klienta/trenéra má vlastní menu, bez hledání a laboratorních akcí
            "portal": logged and user.role in PORTAL_HOME}


def booking_counts(request):
    """Počet nových objednávek do menu – jen pro ty, kdo je vyřizují."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.sees_identity:
        return {}
    from . import entrance as vchod

    if vchod.is_outer():                   # objednávky jsou data klientů – jen v laboratoři
        return {}
    from apps.booking.models import BookingRequest

    return {"nove_objednavky": BookingRequest.objects.for_user(user)
            .filter(status=BookingRequest.Status.NEW).count()}


def remark_counts(request):
    """
    Připomínky do menu: správci u Nastavení kolik nových čeká na vyřízení, autorovi
    u Připomínky kolik odpovědí ještě nečetl.
    """
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    from . import access, remark_views
    from . import entrance as vchod
    from .models import Remark

    if vchod.is_outer():                   # připomínky zvenku jen přibývají, čtou se v laboratoři
        return {}
    counts = {"nove_odpovedi": remark_views.unread_answers(user).count()}
    if access.manage(user):
        counts["nove_pripominky"] = Remark.objects.filter(
            organization=user.organization, status=Remark.Status.OPEN).count()
    return counts


def access_flags(request):
    """Co účet smí a na co vidí – pro menu a tlačítka (apps.core.access)."""
    from . import access

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not access.is_lab(user):
        return {"pristup": {}}
    from .middleware import write_rules

    rules = [] if access.manage(user) else write_rules(user)
    return {"pristup": access.flags(user),
            "pravidla_zapisu": rules if any(reason for _, reason in rules) else []}
