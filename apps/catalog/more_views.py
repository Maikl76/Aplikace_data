"""
Metodika testování → Další nastavení (docs/metodika.md): všechno, co běžná příprava produktu
nepotřebuje, na jedné stránce s větou, k čemu to je. Produkty a Články vedou metodika krok za
krokem; sem se chodí měnit testy, sporty, vzhled zprávy a hodnoty s historií.

Vypnuté části (Co aplikace ukazuje, apps/core/modules.py) a na vnějším vchodu stránky, které
jsou jen v laboratoři, se nenabízejí.
"""

from dataclasses import dataclass

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse

from apps.core import access, entrance, modules

from .models import ChangeThreshold, Norm


@dataclass
class Item:
    key: str
    title: str
    text: str
    url: str
    waiting: str = ""         # co tu čeká na rozhodnutí: „2 návrhy čekají“, „1 soubor čeká“


def _waiting(user) -> dict[str, str]:
    """Co čeká v Dalším nastavení: návrhy (normy, MDC, upozornění, poznatky) a neznámé soubory."""
    from apps.evidence import insights
    from apps.reports.narrative import plural
    from apps.rules.models import Rule

    shared = Q(organization__isnull=True) | Q(organization=user.organization)
    counts = {
        "normy": Norm.objects.filter(shared, status=Norm.Status.PROPOSED).count(),
        "mdc": ChangeThreshold.objects.filter(status=ChangeThreshold.Status.PROPOSED).count(),
        # vzorová pravidla katalogu jsou návrhy bez navrhovatele – ta na nikoho nečekají
        "pravidla": Rule.objects.filter(shared, status=Rule.Status.PROPOSED).filter(
            Q(ai__isnull=False) | Q(proposed_by__isnull=False)).count(),
        "poznatky": insights.counts(user)[insights.Status.PROPOSED],
    }
    out = {key: f"{n} {plural(n, 'návrh čeká', 'návrhy čekají', 'návrhů čeká')}"
           for key, n in counts.items() if n}
    if not entrance.is_outer() and access.can(user, "settings_tests"):
        from apps.ingest.explain import to_explain

        if n := len(to_explain(user)):
            out["pristroje"] = f"{n} {plural(n, 'soubor čeká', 'soubory čekají', 'souborů čeká')}"
    return out


def groups(user) -> list[tuple[str, list[Item]]]:
    """Skupiny odkazů: měření, zpráva, sporty, hodnoty s historií."""
    on, waiting = modules.flags(user), _waiting(user)

    def item(key, title, text, name, waiting_key=""):
        return Item(key, title, text, reverse(name), waiting.get(waiting_key, ""))

    out = [
        ("Měření", [
            item("testy", "Testy", "Co se při testu měří, kolik pokusů, čím a hlavní výsledek.",
                 "test_list"),
            *([item("pristroje", "Přístroje",
                    "Ze kterých přístrojů aplikace čte soubory a co je v jejich sloupcích.",
                    "device_list", "pristroje")] if access.can(user, "settings_tests") else []),
            item("dotazniky", "Dotazníky", "Co se ptáme klienta před měřením a po něm.",
                 "questionnaires_settings")]),
        ("Zpráva a odpovědnost", [
            item("sablony", "Jak zpráva vypadá",
                 "Krátká pro klienta a trenéra, podrobná pro lékaře; vlastní podoba.",
                 "report_templates"),
            item("odpovednosti", "Kdo za co odpovídá", "Komu patří který produkt a sport.",
                 "responsibilities")]),
        ("Sporty", [
            item("sporty", "Zaměření a baterie",
                 "Sporty a jiná zaměření; které testy se v nich měří najednou.", "sport_list")
            if on["sporty"] else
            item("sporty", "Sporty", "Sport u klienta určuje, které hodnoty pro něj platí.",
                 "sport_list"),
            *([item("naroky", "Nároky sportu",
                    "Co ve sportu rozhoduje. Zpráva pak řekne, co je u klienta silná stránka "
                    "a kde má rezervu.", "sport_demands")] if on["naroky"] else []),
            *([item("poznatky", "Poznatky z článků",
                    "Věty pro sport: proč na schopnosti záleží a jaký trénink pomáhá.",
                    "insight_list", "poznatky")] if on["naroky"] else []),
            *([item("hodnoceni", "Hodnocení sportu",
                    "Kontrola jednoho sportu: co zpráva umí a co jí chybí; zkouška na hodnotě.",
                    "sport_chain")] if on["hodnoceni"] else [])]),
        ("Všechny hodnoty na jednom místě", [
            item("normy", "Normy",
                 "Srovnávací hodnoty z článků i vlastní; tady je upřesníte jen pro sport.",
                 "norms_settings", "normy"),
            *([item("mdc", "MDC",
                    "Chyba měření: o kolik se výsledek musí změnit, aby to nebyla nepřesnost.",
                    "mdc_settings", "mdc")] if on["mdc"] else []),
            item("pravidla", "Pravidla",
                 "Kdy zpráva upozorní a co doporučí; i složitější podmínky.",
                 "rules_settings", "pravidla"),
            item("popisy", "Popisy pro klienta",
                 "Co ukazatele a testy znamenají – pro klienta i trenéra.", "client_texts"),
            item("reference", "Interní reference",
                 "Naši klienti: z koho se počítá srovnání a jaké jsou skupiny.",
                 "reference_settings")]),
    ]
    if entrance.is_outer():
        out = [(title, [i for i in items if entrance.url_visible(i.url)]) for title, items in out]
    return [(title, items) for title, items in out if items]


@login_required
def method_settings(request):
    return render(request, "catalog/more.html", {"groups": groups(request.user)})
