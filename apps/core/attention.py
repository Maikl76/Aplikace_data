"""
Čeká na správce: co má udělat právě správce – větou a tlačítkem. Ukazuje to Přehled
a asistentka („Co teď“). Patří sem jen práce, kterou nikdo jiný neudělá; na čem pracuje
metodik nebo laborant, tu není. Když nic nečeká, nic se neukáže.
"""

from dataclasses import dataclass

from django.conf import settings
from django.urls import reverse

from . import access, entrance


@dataclass(frozen=True)
class Item:
    key: str
    title: str
    text: str
    button: str
    url: str                      # kam tlačítko vede; s ``action`` adresa, kam se odešle
    action: str = ""              # stačí jedno kliknutí (POST s akce=…)
    why: str = ""                 # proč na tom záleží (asistentka)


WHY = {
    "zaloha": "Záloha je jediná cesta zpět, když se pokazí disk nebo někdo něco omylem smaže.",
    "kopie": "Záloha na stejném disku jako data před vadou disku nechrání.",
    "disk": "Bez místa se neuloží záloha ani nové soubory z přístrojů.",
    "udrzba": "Údržba dělá denní zálohu, uklízí a posílá klientům připomínky měření.",
    "slozka": "Dokud složku nikdo nehlídá, soubory z přístroje se nahrávají ručně.",
    "klice": "Šifrovací klíče chrání jména a genetické výsledky klientů.",
    "heslo": "S heslem z návodu se k datům klientů dostane kdokoli.",
    "pristup": "Kolega bez nastaveného přístupu nevidí, co ke své práci potřebuje.",
    "kolegove": "Každý má pracovat pod vlastním účtem: podle něj se řídí, co vidí, "
                "a v historii je, kdo co udělal.",
    "odpovida": "Za co nikdo neodpovídá, to nemá kdo připravit a zpráva o tom mlčí.",
    "pripominky": "Podle připomínek se aplikace mění; autor uvidí, co jste odpověděli.",
}
# Totéž bez jmen lidí a účtů – pro jazykový model asistentky (může běžet i mimo laboratoř).
WITHOUT_NAMES = {"heslo": "Heslo z instalace", "pristup": "Kolega bez určeného přístupu"}


def items(user) -> list[Item]:
    """Co čeká na správce, od nejdůležitějšího. Ostatním účtům a zvenku nic."""
    if not access.manage(user) or entrance.is_outer():
        return []
    org = user.organization
    if org is None:
        # jen na serveru s víc pracovišti, jinak ho účet dostane při přihlášení sám
        return [Item("ucet", "Váš účet nemá pracoviště", "Přiřadí ho správce serveru.",
                     "Vybrat pracoviště", f"/admin/core/user/{user.pk}/change/")]
    return [*_operations(org), *_security(user, org), *_people(user, org), *_method(user),
            *_remarks(org)]


def _item(key: str, title: str, text: str, button: str, url: str, action: str = "") -> Item:
    return Item(key, title, text, button, url, action, WHY.get(key, ""))


def _operations(org) -> list[Item]:
    from . import maintenance

    info = maintenance.status(org)
    page = reverse("operations")
    out = []
    for p in info["problems"]:
        if p["key"] == "udrzba" and any(i.key == "zaloha" for i in out):
            continue                         # údržba neběží = nezálohuje se, stačí říct jednou
        if p["key"] == "zaloha" and info["sqlite"]:
            out.append(_item("zaloha", p["title"], p["text"], "Zálohovat teď", page, "zaloha"))
        elif p["key"] == "kopie":
            out.append(_item("kopie", p["title"], p["text"], "Zálohovat teď", page, "zaloha"))
        else:
            out.append(_item(p["key"], p["title"], p["text"], "Podrobnosti", page))
    if info["copy"]["available"] and info["copy"]["missing"]:
        out.append(_item("kopie", "Záloha je jen na tomhle počítači",
                         "Kdyby se pokazil disk, přijdete o data i o zálohu. Vyberte ještě flash "
                         "disk nebo síťový disk.", "Vybrat místo", reverse("backup_copy")))
    return out


def _security(user, org) -> list[Item]:
    from apps.genetics import crypto as genetics_crypto

    from . import colleagues

    out = []
    if not settings.IDENTITY_ENCRYPTION_KEY or not genetics_crypto.configured():
        what = ("Jména klientů" if not settings.IDENTITY_ENCRYPTION_KEY
                else "Genetické výsledky")
        out.append(_item("klice", "Chybí šifrovací klíč",
                         f"{what} se neuloží, dokud ho nedoplníte.", "Jak ho doplnit",
                         reverse("settings_more") + "#klice"))
    for person in colleagues.with_install_password(org):
        mine = person.pk == user.pk
        out.append(_item("heslo", f"Účet {person.get_username()} má heslo z instalace",
                         "Zná ho každý, kdo četl návod.",
                         "Změnit heslo" if mine else "Otevřít účet",
                         reverse("my_account") if mine else reverse("colleague", args=[person.pk])))
    return out


def _people(user, org) -> list[Item]:
    from .models import User
    from .roles import COLLEAGUE_ROLES

    others = (User.objects.filter(organization=org, role__in=COLLEAGUE_ROLES,
                                  deleted_at__isnull=True).exclude(pk=user.pk))
    if not others.exists():
        return [_item("kolegove", "Zatím jste tu jen vy",
                      "Založte kolegům účty, ať každý pracuje pod svým jménem.", "Nový kolega",
                      reverse("colleague_new"))]
    waiting = access.unconfigured(org)
    out = []
    for person in waiting[:3]:
        name = person.get_full_name() or person.get_username()
        profile = getattr(person, "access", None)
        sees = access.scope_of(profile) if profile is not None else None
        out.append(_item("pristup", f"{name}: určete, které klienty uvidí",
                         "Teď nevidí nikoho." if sees is not None and sees.empty
                         else "Zatím platí jen to, co patří k roli.", "Určit",
                         reverse("colleague", args=[person.pk])))
    if len(waiting) > 3:
        out.append(_item("pristup", f"Další účty bez určeného přístupu: {len(waiting) - 3}", "",
                         "Kolegové", reverse("colleagues")))
    return out


def _method(user) -> list[Item]:
    """Produkty a sporty, za které nikdo neodpovídá; bez metodiků jejich další krok sám."""
    from apps.catalog import responsibility

    names = responsibility.without_owner(user)
    if names is not None:
        if not names:
            return []
        shown = ", ".join(names[:4]) + (f" a další ({len(names) - 4})" if len(names) > 4 else "")
        return [_item("odpovida", "Chybí odpovědný metodik", f"Nikdo neodpovídá za: {shown}.",
                      "Určit", reverse("responsibilities"))]
    step = responsibility.product_step(user, only_mine=True)
    if step["done"]:
        return []
    return [Item("produkty", "Produkty čekají na přípravu", step["text"], step["button"],
                 step["url"], why="Každá odpověď u výsledku je ve zprávě jedna věta.")]


def _remarks(org) -> list[Item]:
    from apps.reports.narrative import plural

    from .models import Remark

    waiting = Remark.objects.filter(organization=org, status=Remark.Status.OPEN)
    n = waiting.count()
    if not n:
        return []
    text = " ".join(waiting.latest("created_at").text.split())
    return [_item("pripominky",
                  f"{n} {plural(n, 'nová připomínka', 'nové připomínky', 'nových připomínek')}",
                  f"Poslední: {text[:90]}{'…' if len(text) > 90 else ''}", "Přečíst",
                  reverse("remarks"))]
