"""
Účty kolegů: správce založí účet s rolí a dostane jednorázový odkaz, kterým
si kolega nastaví heslo. E‑mail není potřeba – odkaz předá správce sám.
Odkaz nese kousek otisku hesla, takže po nastavení hesla přestane platit;
stejný odkaz slouží i jako „zapomenuté heslo“ bez poštovního serveru.

Smazání účtu (``delete_colleague``): účet, který v aplikaci nic neudělal, zmizí
z databáze celý. Účet s historií (audit, měření, zprávy, rozhodnutí) se vyprázdní –
nepřihlásí se, uvolní přihlašovací jméno, nemá e-mail, heslo ani oprávnění a zmizí
ze seznamů; zůstane jen jméno, aby historie dál řekla, kdo co udělal.
"""

import re
import unicodedata
from collections import Counter

from django.contrib.auth.hashers import check_password
from django.core import signing
from django.db import transaction
from django.utils import timezone

from . import access, entrance
from .models import Role, User, default_organization
from .roles import COLLEAGUE_ROLES, STAFF_ROLES, sync_groups

LINK_SALT = "nastaveni-hesla"
LINK_DAYS = 7
LINK_MAX_AGE = LINK_DAYS * 24 * 60 * 60
USERNAME = re.compile(r"[a-z0-9][a-z0-9._@-]{2,149}")


class ColleagueError(Exception):
    """Srozumitelná chyba pro uživatele."""


def suggest_username(first_name: str, last_name: str) -> str:
    """jmeno.prijmeni bez diakritiky; při kolizi s číslem na konci."""
    raw = ".".join(part for part in (first_name, last_name) if part.strip())
    base = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9.]+", "", base).strip(".") or "kolega"
    name, n = base, 2
    while User.objects.filter(username__iexact=name).exists():
        name, n = f"{base}{n}", n + 1
    return name


def give_workplace(sender, user, **kwargs) -> None:
    """
    Po přihlášení: účet kolegy bez pracoviště (založený příkazem createsuperuser) dostane to
    jediné, které tu je. Co smí, tím nezíská, to potvrzuje správce v Kolegové.
    """
    if (user.organization_id is None and user.role in COLLEAGUE_ROLES
            and not entrance.is_outer() and (organization := default_organization())):
        user.organization = organization
        user.save(update_fields=["organization"])


@transaction.atomic
def create_colleague(organization, *, role: str, first_name: str, last_name: str,
                     username: str = "", email: str = "") -> User:
    """Nový účet bez hesla; heslo si kolega nastaví z odkazu."""
    if role not in COLLEAGUE_ROLES:
        raise ColleagueError("Tahle role se jako účet kolegy nezakládá.")
    if organization is None:
        raise ColleagueError("Účet potřebuje pracoviště – nejdřív ho založte.")
    first_name, last_name = first_name.strip(), last_name.strip()
    if not first_name or not last_name:
        raise ColleagueError("Vyplňte jméno a příjmení.")
    username = username.strip().lower() or suggest_username(first_name, last_name)
    if not USERNAME.fullmatch(username):
        raise ColleagueError("Uživatelské jméno: malá písmena bez diakritiky, číslice, tečka, "
                             "pomlčka nebo podtržítko; aspoň 3 znaky.")
    if User.objects.filter(username__iexact=username).exists():
        raise ColleagueError(f"Uživatelské jméno „{username}“ už někdo má.")
    user = User(username=username, first_name=first_name[:150], last_name=last_name[:150],
                email=email.strip().lower()[:254], organization=organization, role=role,
                is_staff=role in STAFF_ROLES)
    user.set_unusable_password()
    user.save()
    sync_groups(user)
    if role != Role.COACH:
        access.initial_for(user)   # šablona podle role, zatím bez sportů – nastaví správce
    return user


# Heslo, které dostane správce při založení aplikace na počítači (zalozit.bat, seed_demo). Je
# v návodu, takže ho zná každý; kdo ho nezměnil, na toho upozorní Přehled správce.
INSTALL_PASSWORD = "demo-heslo-1234"
INSTALL_ACCOUNTS = ("admin", "metodik", "trener")


def install_passwords(organization, known: dict | None = None) -> dict:
    """
    Účty založené instalací: {přihlašovací jméno: [otisk hesla, má ještě heslo z instalace]}.
    Ověření hesla schválně trvá, proto se dělá v denní údržbě a jen u změněného hesla
    (``known`` = minulý výsledek).
    """
    out = {}
    for user in User.objects.filter(organization=organization, username__in=INSTALL_ACCOUNTS,
                                    is_active=True):
        mark = user.password[-12:]
        old = (known or {}).get(user.username)
        out[user.username] = (old if old and old[0] == mark else
                              [mark, check_password(INSTALL_PASSWORD, user.password)])
    return out


def with_install_password(organization) -> list[User]:
    """Komu heslo z instalace pořád platí (podle poslední denní údržby)."""
    found = (organization.maintenance_log or {}).get("hesla_z_instalace") or {}
    marks = {name: mark for name, (mark, still) in found.items() if still}
    return [user for user in User.objects.filter(organization=organization, is_active=True,
                                                 username__in=marks)
            if user.password[-12:] == marks[user.username]]


def password_link_token(user) -> str:
    """Podepsaný odkaz; nastavení hesla ho zneplatní (nese kousek otisku hesla)."""
    return signing.dumps({"u": user.pk, "h": user.password[-12:]}, salt=LINK_SALT)


def user_from_password_link(token: str):
    """Účet, kterému odkaz patří; None po vypršení, po nastavení hesla nebo u vypnutého účtu."""
    try:
        data = signing.loads(token, salt=LINK_SALT, max_age=LINK_MAX_AGE)
    except signing.BadSignature:
        return None
    user = (User.objects.filter(pk=data.get("u"), is_active=True)
            .exclude(role=Role.ATHLETE).first())
    if user is None or user.password[-12:] != data.get("h"):
        return None
    return user


def set_password(user, password: str) -> None:
    user.set_password(password)
    user.save(update_fields=["password"])


# ---------------------------------------------------------------------------
# Smazání účtu
# ---------------------------------------------------------------------------

DELETED_PREFIX = "smazany-"


def history_of(user) -> list[str]:
    """
    Co na účet v aplikaci přímo odkazuje – záznamy auditu, měření, zprávy, rozhodnutí,
    sdílení… („audit: 12“). Prázdné = účet nic neudělal. Přístup účtu, skupiny
    a členství (garant, metodik oblasti) historie nejsou. Jen počty (count), ne načtení
    záznamů – i u účtu s desítkami tisíc záznamů auditu je to hned.
    """
    from .models import Access

    found = Counter()
    for rel in User._meta.get_fields(include_hidden=True):
        if not (rel.auto_created and not rel.concrete and (rel.one_to_one or rel.one_to_many)):
            continue
        model = rel.related_model
        # vlastní přístup účtu a vazby M2M (členství) historie nejsou; cizí přístup, který
        # účet naposledy nastavil (Access.updated_by), ano
        if (model is Access and rel.field.name == "user") or model._meta.auto_created:
            continue
        if count := model._base_manager.filter(**{rel.field.name: user}).count():
            found[str(model._meta.verbose_name_plural)] += count
    return [f"{name}: {count}" for name, count in sorted(found.items())]


@transaction.atomic
def delete_colleague(user, *, by) -> dict:
    """
    Smaže účet kolegy (i trenéra). Bez historie zmizí celý; s historií se vyprázdní
    a zůstane jen jméno pro historii („Jan Novák (smazaný účet)“). Vlastní účet ani
    účet správce serveru (superuživatel) se tady nemaže. Vrací údaje pro audit.
    """
    from apps.subjects.models import Sharing

    from .models import Access

    if user.pk == by.pk:
        raise ColleagueError("Vlastní účet tady smazat nejde.")
    if user.is_superuser:
        raise ColleagueError("Účet s plnými právy správy serveru se v aplikaci nemaže.")
    if user.role not in COLLEAGUE_ROLES or user.is_deleted:
        raise ColleagueError("Tenhle účet se tady mazat nedá.")
    info = {"pk": user.pk, "kolega": user.get_username(), "jmeno": user.get_full_name(),
            "role": user.role}
    history = history_of(user)
    if not history:
        user.delete()
        return {**info, "smazano": "celý účet (v aplikaci nic neudělal)", "historie": []}

    now = timezone.now()
    # trenér: klienti, kteří s ním sdíleli výsledky, to v portálu uvidí jako odvolané
    revoked = (Sharing.objects.filter(coach=user, status__in=(Sharing.Status.ACTIVE,
                                                               Sharing.Status.REQUESTED))
               .update(status=Sharing.Status.REVOKED, decided_by=by, decided_at=now,
                       note="Účet trenéra smazán v laboratoři."))
    Access.objects.filter(user=user).delete()
    for field in User._meta.many_to_many:              # skupiny a jednotlivá oprávnění
        getattr(user, field.name).clear()
    for rel in User._meta.related_objects:             # garant, metodik oblasti…
        if rel.many_to_many:
            getattr(user, rel.get_accessor_name()).clear()
    user.username = f"{DELETED_PREFIX}{user.pk}"
    user.email = ""
    user.set_unusable_password()
    user.is_active = user.is_staff = False
    user.deleted_at = now
    user.save()
    return {**info, "smazano": "účet vyprázdněn, jméno zůstává v historii",
            "historie": history[:20], "sdileni_odvolano": revoked}

