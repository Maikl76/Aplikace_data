"""
Co aplikace ukazuje (Nastavení → Pracoviště a týmy → Co aplikace ukazuje; docs/moduly.md).

Části Metodiky testování, které jde vypnout, aby aplikace byla jednodušší. Vypnutá část
zmizí z menu (Další nastavení metodiky), z postupů, z Kdo za co odpovídá, z rad
asistentky a z nápovědy; zprávy ji nepoužijí:

- **Hodnocení sportu** – stránka, co ve sportu chybí, aby zpráva hodnotila;
- **MDC** (a SWC) – nejmenší skutečná změna; zprávy a karty u změny napíšou jen, o kolik
  se hodnota změnila (vyšší / nižší), bez posouzení, zda je změna skutečná;
- **Nároky sportu** – které schopnosti ve sportu rozhodují; zpráva bez části
  „Co to znamená pro váš sport“;
- **Zaměření a baterie** – testuje se podle produktů nebo vlastní sady testů; sport
  u sportovce zůstává (podle něj platí normy a interní reference).

Výchozí je vše zapnuté. Přepínač je u pracoviště; výpočty bez účtu (zpráva na pozadí,
příkazy správy) se řídí pracovišti instalace – část je vypnutá, když ji vypnula všechna
aktivní pracoviště (instalace má zpravidla jedno).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Module:
    key: str
    field: str
    label: str
    off_text: str          # co vypnutí udělá – věta pro nastavení
    paths: tuple = ()      # adresy stránek části (začátek cesty)


MODULES = (
    Module("hodnoceni", "show_sport_chain", "Hodnocení sportu",
           "Z Dalšího nastavení zmizí Hodnocení sportu (co ve sportu chybí, aby zpráva "
           "hodnotila).",
           (r"^/nastaveni/hodnoceni/",)),
    Module("mdc", "show_mdc", "MDC a SWC",
           "U výsledků zmizí otázka „Je změna skutečná?“ a z Dalšího nastavení MDC. Zprávy "
           "a karty u změny napíšou jen, o kolik se hodnota změnila (vyšší, nižší).",
           (r"^/nastaveni/mdc/",)),
    Module("naroky", "show_demands", "Nároky sportu",
           "Z Dalšího nastavení zmizí Nároky sportu a ze zpráv část „Co to znamená pro váš "
           "sport“.",
           (r"^/nastaveni/naroky/",)),
    Module("sporty", "show_sports", "Zaměření a baterie",
           "Zmizí skládání testů pro sporty; testuje se podle produktů nebo vlastní sady testů. "
           "Sport u sportovce zůstane, platí podle něj normy.",
           # seznam sportů (/sporty/) zůstává – sport u sportovce je potřeba pro normy
           (r"^/sporty/\d+/baterie/", r"^/sporty/baterie/", r"^/sporty/polozka/")),
)
BY_KEY = {m.key: m for m in MODULES}
_PATHS = [(re.compile(p), m) for m in MODULES for p in m.paths]

TTL = 5.0                  # s – jak dlouho platí načtený stav instalace (výpočty bez účtu)
_cache: dict = {}


def enabled(key: str, organization=None) -> bool:
    """Je část zapnutá? S pracovištěm podle něj, jinak podle pracovišť instalace."""
    module = BY_KEY[key]
    if organization is not None:
        return bool(getattr(organization, module.field, True))
    return _installation().get(key, True)


def _installation() -> dict:
    now = time.monotonic()
    if _cache and now - _cache["at"] < TTL:
        return _cache["flags"]
    from .models import Organization

    rows = list(Organization.objects.filter(is_active=True)
                .values(*(m.field for m in MODULES)))
    flags = {m.key: not rows or any(r[m.field] for r in rows) for m in MODULES}
    _cache.update(at=now, flags=flags)
    return flags


def forget() -> None:
    """Po změně nastavení (a v testech) – další dotaz načte stav znovu."""
    _cache.clear()


def flags(user) -> dict:
    """{klíč: zapnuto} pro šablony a menu – podle pracoviště účtu."""
    organization = getattr(user, "organization", None) if user is not None else None
    return {m.key: enabled(m.key, organization) for m in MODULES}


def for_path(path: str) -> Module | None:
    """Část, ke které adresa patří (stránka vypnuté části se neotevře)."""
    for pattern, module in _PATHS:
        if pattern.match(path):
            return module
    return None


def off_for(user, key: str) -> bool:
    return not enabled(key, getattr(user, "organization", None))
