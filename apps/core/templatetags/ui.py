"""
Drobnosti pro vzhled: ikony a iniciály.

Ikony jsou jednoduché čárové SVG přímo v kódu – žádná knihovna z internetu
(fakultní server nemusí mít přístup ven) a barvu přebírají z textu.
"""

import hashlib
import os
from functools import lru_cache

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def tvar(count, forms: str) -> str:
    """Tvar slova k počtu: ``{{ n }} {{ n|tvar:"klient,klienti,klientů" }}``."""
    from apps.reports.narrative import plural

    return plural(count, *forms.split(","))


_PATHS = {
    "home": '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    "user": '<circle cx="12" cy="8" r="3.5"/><path d="M5.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/>'
             '<path d="M16 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18 14.8c1.9.7 3.1 2.4 3.5 5.2"/>',
    "activity": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "file": '<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h6"/>',
    "upload": '<path d="M12 16V4"/><path d="M7 9l5-5 5 5"/><path d="M4 16v4h16v-4"/>',
    "settings": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/>'
                '<circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/>'
                '<circle cx="18" cy="18" r="2"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4'
           'M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "logout": '<path d="M15 4h4v16h-4"/><path d="M10 8l-4 4 4 4"/><path d="M6 12h10"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M10.8 12.2L20 3"/><path d="M16 7l3 3"/>'
           '<path d="M18.5 4.5l2 2"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "arrow-up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "arrow-down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "minus": '<path d="M5 12h14"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v4M12 17.5v.5"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "chevron-right": '<path d="M9 5l7 7-7 7"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/>'
            '<circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "book": '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/>'
            '<path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/><path d="M8 7h8M8 11h6"/>',
    "timer": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2M10 2h4M12 2v3"/>',
    "qr": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/>'
          '<rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM20 14v.01M14 20h.01'
          'M17 17h4v4h-4"/>',
    "printer": '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/>'
               '<path d="M7 14h10v7H7z"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.5"/>',
    "inbox": '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5 5h14l2 8v6H3v-6z"/>',
    "grid": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M9 4v16"/>',
    "download": '<path d="M12 4v12"/><path d="M7 11l5 5 5-5"/><path d="M4 20h16"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>'
             '<path d="M10 11v6M14 11v6"/>',
    "dna": '<path d="M7 3c0 6 10 6 10 12M17 3c0 6-10 6-10 12M7 15c0 2 .5 4 1 6M17 15c0 2-.5 4-1 6M8 7h8M8 11h8"/>',
    "play": '<path d="M7 5v14l11-7z"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/>'
              '<circle cx="12" cy="12" r="1"/>',
    "clipboard": '<rect x="5" y="4.5" width="14" height="16.5" rx="2"/>'
                 '<path d="M9 4.5V3h6v1.5"/><path d="M8.5 10h7M8.5 14h7M8.5 18h4"/>',
    "package": '<path d="M12 3l8.5 4.5v9L12 21l-8.5-4.5v-9z"/><path d="M3.5 7.5L12 12l8.5-4.5"/>'
               '<path d="M12 12v9"/><path d="M7.8 5.3l8.4 4.6"/>',
    "gauge": '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-5.5"/><path d="M7 17h10"/>',
    "chart": '<path d="M4 20h16"/><path d="M6.5 20v-6M11 20V8M15.5 20v-9M20 20V5"/>',
}

# Části aplikace, jejichž stránky leží pod různými adresami: položka menu je
# aktivní na kterékoli z nich (a jiná položka ji může vyloučit).
SECTION_PATHS = {
    # Metodika testování: produkty, sporty a testy pod /sporty/, ostatní stránky (Další
    # nastavení, podrobnosti hodnot) historicky pod /nastaveni/. Články mají v menu svou položku.
    "metodika": ("/sporty/", "/nastaveni/metodika/", "/nastaveni/mdc/",
                 "/nastaveni/normy/", "/nastaveni/pravidla/",
                 "/nastaveni/dotazniky/", "/nastaveni/reference/", "/nastaveni/hodnoceni/"),
    # Zprávy i s podobou zpráv (Další nastavení); z Metodiky patří podoba k ní (v_metodice)
    "zpravy": ("/zpravy/", "/nastaveni/sablony-zprav/"),
    # Nastavení (jen správce): Kolegové, Pracoviště, Další nastavení a co je pod ním
    "nastaveni": ("/kolegove/", "/nastaveni/pracoviste/", "/nastaveni/dalsi/",
                  "/nastaveni/provoz/", "/nastaveni/prenos/", "/nastaveni/historie/", "/pripominky/",
                  "/asistentka/dotazy/"),
}


@register.simple_tag
def icon(name: str, css: str = "") -> str:
    paths = _PATHS.get(name, "")
    return mark_safe(
        f'<svg class="{css}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{paths}</svg>'
    )


@register.filter
def mmss(seconds) -> str:
    """180 → „3:00“ (délka pauzy a podobně)."""
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return ""
    return f"{seconds // 60}:{seconds % 60:02d}"


@register.filter
def initials(name: str) -> str:
    """„Petr Novák“ → „PN“, „FTVS-0012“ → „12“."""
    parts = [p for p in str(name or "").replace("-", " ").split() if p]
    if not parts:
        return "?"
    if parts[0].upper() == "FTVS" and len(parts) > 1:
        return parts[-1].lstrip("0")[-2:] or "0"
    return "".join(p[0] for p in parts[:2]).upper()


@register.filter
def klic(mapping, key):
    """Hodnota ze slovníku v šabloně – {{ slovnik|klic:polozka }}; prázdné, když chybí."""
    try:
        return mapping.get(key, "") if mapping else ""
    except AttributeError:
        return ""


@register.simple_tag(takes_context=True)
def nav_link(context, url_name: str, label: str, icon_name: str, prefix: str = "",
             badge: int = 0, css: str = "", exclude: str = ""):
    """
    Položka menu; aktivní podle začátku cesty. ``badge`` = počet k vyřízení,
    ``css`` = třída navíc (např. nav-hlavni – Přehled odlišený barvou),
    ``exclude`` = začátek cesty, který patří jiné položce (Individuální
    testování /mereni/novy/ pod Přehledem testování /mereni/). ``prefix``
    i ``exclude`` může být i název části ze ``SECTION_PATHS`` (např. „metodika“).
    """
    from django.urls import reverse

    request = context.get("request")
    url = reverse(url_name) if not url_name.startswith("/") else url_name
    path = request.path if request else ""
    prefixes = SECTION_PATHS.get(prefix) or (prefix or url,)
    excluded = SECTION_PATHS.get(exclude) or ((exclude,) if exclude else ())
    active = path == url if url == "/" else path.startswith(tuple(prefixes))
    if active and excluded and path.startswith(tuple(excluded)):
        active = False
    if "v_metodice" in context:            # stránka dvou sekcí: platí ta, ze které se přišlo
        active = prefix == "metodika" if context["v_metodice"] else (
            active and prefix != "metodika")
    count = format_html('<span class="nav-pocet" title="k vyřízení">{}</span>', badge) if badge else ""
    classes = "nav-link" + (" active" if active else "") + (f" {css}" if css else "")
    return format_html('<a href="{}" class="{}">{}<span>{}</span>{}</a>',
                       url, classes, mark_safe(icon(icon_name)), label, count)


# Stránky, na které nesmí každý účet laboratoře: název adresy → oprávnění (apps/core/access.py).
NEEDS = {"import_list": "measure", "import_more": "measure", "session_create": "measure",
         "booking_list": "bookings", "booking_offers": "bookings",
         "colleagues": "manage", "colleague_new": "manage", "workplace_org": "manage",
         "settings_more": "manage", "remarks": "manage", "operations": "manage",
         "transfer_settings": "manage", "assistant_questions": "manage"}


@register.simple_tag(takes_context=True)
def kam(context, url_name: str, label: str, css: str = "link"):
    """
    Odkaz v textu nápovědy: ukáže se jen účtu, který stránku smí otevřít – ostatním zůstane
    prostý text. Nápověda tak nikoho nepošle na „Odepřeno“.
    """
    from django.urls import reverse

    need = NEEDS.get(url_name)
    if need and not (context.get("pristup") or {}).get(need):
        return label
    return format_html('<a class="{}" href="{}">{}</a>', css, reverse(url_name), label)


@register.simple_tag
def static_v(path: str) -> str:
    """
    Adresa statického souboru s otiskem obsahu (?v=…).

    Prohlížeč si styly a skripty pamatuje. Po aktualizaci aplikace by pak
    ukazoval novou stránku se starými styly – rozsypaný vzhled. Otisk se
    změní s obsahem souboru, takže prohlížeč pozná, že má stáhnout nový.
    """
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static

    url = static(path)
    if "?" in url or len(url.rsplit("/", 1)[-1].split(".")) > 2:
        return url  # už má otisk v názvu (produkční manifest)
    found = finders.find(path)
    if not found:
        return url
    return f"{url}?v={_digest(found, os.path.getmtime(found))}"


@lru_cache(maxsize=64)
def _digest(file_path: str, mtime: float) -> str:
    """Otisk obsahu; počítá se znovu jen po změně souboru (mtime je v klíči)."""
    with open(file_path, "rb") as fh:
        return hashlib.md5(fh.read(), usedforsecurity=False).hexdigest()[:10]


@register.inclusion_tag("core/_steps.html", takes_context=True)
def steps(context, steps, heading, may_act=True, compact=False, done_label="vše hotovo",
          intro="", remark=True, fold_done=False):
    """
    Kroky průvodce – stejná součástka pro celou aplikaci (apps/core/steps.py).
    Postup je sbalený do jednoho řádku (název, kolik je hotovo, další krok) – karty
    se ukážou po rozkliknutí, aby stránka nepůsobila zmateně.
    ``may_act``: smí uživatel klikat na tlačítka; ``compact``: menší karty
    s názvem jako odkazem (kotvy na stránce); ``remark``: odkaz Připomínka;
    ``fold_done``: dřívější volba portálu (sbalit hotový postup) – sbalené je teď vše.
    """
    from django.urls import reverse
    from django.utils.http import urlencode

    from apps.core.models import Role
    from apps.core.steps import arrow_class, grid_class, next_step

    request = context.get("request")
    user = getattr(request, "user", None)
    is_admin = bool(user is not None and (user.is_superuser or user.role == Role.ADMIN))
    remark_url = ""
    if remark and request is not None:
        remark_url = reverse("remark_new") + "?" + urlencode(
            {"stranka": request.get_full_path(), "oddil": heading})
    # Tlačítko na právě otevřenou stránku by ji jen znovu načetlo (a vypadalo, že nic
    # nedělá) – skočí místo toho na obsah pod postupem.
    path = request.path if request is not None else None
    shown = [{**s, "here": bool(s.get("url")) and "#" not in s["url"]
              and s["url"].split("?")[0] == path} for s in steps]
    upcoming = next_step(shown)
    return {"steps": shown, "next_step": upcoming, "heading": heading,
            "done_count": sum(1 for s in shown if s.get("done")),
            "may_act": may_act, "compact": compact, "done_label": done_label, "intro": intro,
            "is_admin": is_admin, "grid": grid_class(len(steps)),
            "arrows": arrow_class(len(steps)), "remark_url": remark_url}


@register.filter
def s_poctem(label, n):
    """Část balíčku nastavení s počtem: „1 sport“, „3 články“."""
    from apps.catalog.transfer import with_count

    return with_count(label, int(n or 0))


@register.filter
def ze(n) -> str:
    """„ze 4“, „z 8“ – předložka podle toho, jak se číslo čte (apps/core/cestina.py)."""
    from apps.core import cestina

    return cestina.ze(n)


@register.filter
def maly_zacatek(name) -> str:
    """Název do věty: malé první písmeno, zkratky zůstanou („výška výskoku (CMJ)“, „VO2max“)."""
    from apps.core import cestina

    return cestina.maly_zacatek(str(name))
