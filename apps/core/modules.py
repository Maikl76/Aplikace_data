"""
Co aplikace ukazuje (Nastavení → Pracoviště; docs/moduly.md).

Části Metodiky testování, které jde vypnout, aby aplikace byla jednodušší. Vypnutá část
zmizí z menu (Další nastavení metodiky), z postupů, z Kdo za co odpovídá, z rad
asistentky a z nápovědy; zprávy ji nepoužijí:

- **Hodnocení sportu** – stránka, co ve sportu chybí, aby zpráva hodnotila;
- **MDC** (a SWC) – nejmenší skutečná změna; zprávy a karty u změny napíšou jen, o kolik
  se hodnota změnila (vyšší / nižší), bez posouzení, zda je změna skutečná. Zapnout jde
  i jen pro vybrané sporty a produkty (``MdcOnly``), u ostatních platí totéž co po vypnutí;
- **Nároky sportu** – které schopnosti ve sportu rozhodují; zpráva bez části
  „Co to znamená pro váš sport“;
- **Sporty a balíčky** – testuje se podle produktů nebo jednotlivých testů; sport
  u klienta zůstává (podle něj platí normy a interní reference).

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
    Module("sporty", "show_sports", "Sporty a balíčky",
           "Zmizí skládání testů pro sporty; testuje se podle produktů nebo jednotlivých testů. "
           "Sport u klienta zůstane, platí podle něj normy.",
           # seznam sportů (/sporty/) zůstává – sport u klienta je potřeba pro normy
           (r"^/sporty/\d+/baterie/", r"^/sporty/baterie/", r"^/sporty/polozka/")),
)
BY_KEY = {m.key: m for m in MODULES}
_PATHS = [(re.compile(p), m) for m in MODULES for p in m.paths]

@dataclass(frozen=True)
class MdcOnly:
    """Kde se MDC a SWC použijí, když ne všude: klienti sportů, výsledky produktů."""

    names: tuple           # vybrané sporty a produkty slovy
    sports: frozenset
    metrics: frozenset     # výsledky vybraných produktů
    asked: frozenset       # a k nim výsledky z balíčků vybraných sportů (na ty se ptá metodika)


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
                .values("mdc_only", *(m.field for m in MODULES)))
    flags = {m.key: not rows or any(r[m.field] for r in rows) for m in MODULES}
    _cache.update(at=now, flags=flags,
                  mdc_only=_mdc_only([r["mdc_only"] for r in rows if r["show_mdc"]]))
    return flags


def chosen(only, key: str) -> list[str]:
    """Kódy z ``Organization.mdc_only`` (``sporty``, ``produkty``); cizí tvar ze souboru = nic."""
    found = only.get(key) if isinstance(only, dict) else None
    return [code for code in found if isinstance(code, str)] if isinstance(found, list) else []


def _mdc_only(choices: list) -> MdcOnly | None:
    """Výběr všech pracovišť dohromady; None = všude (stačí jedno pracoviště bez výběru)."""
    if not choices or not all(chosen(c, "sporty") or chosen(c, "produkty") for c in choices):
        return None
    from apps.catalog.models import ProtocolMetric, TestKind
    from apps.subjects.models import Sport

    sports = list(Sport.objects.filter(
        code__in=[code for c in choices for code in chosen(c, "sporty")]))
    kinds = list(TestKind.objects.filter(
        code__in=[code for c in choices for code in chosen(c, "produkty")]))
    if not sports and not kinds:
        return None                # vybrané sporty a produkty mezitím někdo smazal
    measured = ProtocolMetric.objects.values_list("metric_id", flat=True)
    metrics = frozenset(measured.filter(protocol__products__in=kinds))
    return MdcOnly(
        tuple(chosen_one.name for chosen_one in [*sports, *kinds]),
        frozenset(sport.pk for sport in sports), metrics, metrics | frozenset(
            measured.filter(protocol__battery_items__battery__sport__in=sports)))


def mdc_only() -> MdcOnly | None:
    """Omezení MDC a SWC na sporty a produkty; None = použijí se všude."""
    _installation()
    return _cache["mdc_only"]


def mdc_asked(metric) -> bool:
    """Ptá se metodika u výsledku, jestli je změna skutečná?"""
    only = mdc_only()
    return only is None or metric.pk in only.asked


def mdc_applies(metric, sport_id) -> bool:
    """Posuzuje se u výsledku klienta tohoto sportu, jestli je změna skutečná?"""
    only = mdc_only()
    return enabled("mdc") and (only is None or sport_id in only.sports
                               or metric.pk in only.metrics)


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
