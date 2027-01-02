"""
Metodika testování → Další nastavení (docs/metodika.md): co se mění jen občas a běžná příprava
to nepotřebuje. Všechno ostatní je u produktu, u sportu, nebo u článku.

Na vnějším vchodu se stránky, které jsou jen v laboratoři, nenabízejí.
"""

from dataclasses import dataclass

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse

from apps.core import access, entrance


@dataclass
class Item:
    key: str
    title: str
    text: str
    url: str
    waiting: str = ""         # co tu čeká na rozhodnutí: „2 návrhy čekají“, „1 soubor čeká“


def _waiting(user) -> dict[str, str]:
    """Co tu čeká: neznámé soubory z přístrojů a návrhy upozornění."""
    from apps.reports.narrative import plural
    from apps.rules.models import Rule

    out = {}
    # vzorová pravidla katalogu jsou návrhy bez navrhovatele – ta na nikoho nečekají
    if n := (Rule.objects.filter(Q(organization__isnull=True) | Q(organization=user.organization),
                                 status=Rule.Status.PROPOSED)
             .filter(Q(ai__isnull=False) | Q(proposed_by__isnull=False)).count()):
        out["pravidla"] = f"{n} {plural(n, 'návrh čeká', 'návrhy čekají', 'návrhů čeká')}"
    if not entrance.is_outer() and access.can(user, "settings_tests"):
        from apps.ingest.explain import to_explain

        if n := len(to_explain(user)):
            out["pristroje"] = f"{n} {plural(n, 'soubor čeká', 'soubory čekají', 'souborů čeká')}"
    return out


def items(user) -> list[Item]:
    waiting = _waiting(user)

    def item(key, title, text, name):
        return Item(key, title, text, reverse(name), waiting.get(key, ""))

    out = [
        item("testy", "Testy", "Co se při testu měří, kolik pokusů a čím.", "test_list"),
        *([item("pristroje", "Přístroje", "Ze kterých přístrojů aplikace čte soubory.",
                "device_list")] if access.can(user, "settings_tests") else []),
        item("dotazniky", "Dotazníky", "Na co se ptáme před měřením a po něm.",
             "questionnaires_settings"),
        item("sablony", "Jak zpráva vypadá",
             "Krátká pro klienta a trenéra, podrobná pro lékaře.", "report_templates"),
        item("reference", "Srovnání s našimi klienty",
             "Kdy má skupina dost lidí, aby se s ní srovnávalo.", "reference_settings"),
        item("pravidla", "Složitější upozornění",
             "Víc výsledků najednou, rozdíl stran, dotazník. Obyčejné upozornění je u výsledku.",
             "rules_settings")]
    return [i for i in out if not entrance.is_outer() or entrance.url_visible(i.url)]


@login_required
def method_settings(request):
    return render(request, "catalog/more.html", {"items": items(request.user)})
