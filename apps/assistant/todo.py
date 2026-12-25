"""
Asistentka – „Co teď“: další kroky napříč aplikací pro přihlášený účet.

Nic nového se tu nepočítá: skládají se kroky, které už jednotlivé části aplikace
počítají z dat (denní režim, stav pracoviště, metodika testování, genetika), a přidává se
k nim věta **proč** na tom záleží. Bez jazykového modelu – asistentka si tu nic nevymyslí.
V metodice je vždy jen jeden další krok u produktů, ne postup na každé stránce.

Která část se komu ukáže, řídí oprávnění účtu (apps.core.access). Krok „nastavuje
správce“ vidí ostatní bez tlačítka. Texty kroků jsou počty a názvy z nastavení;
o konkrétních klientech tu nic není.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.urls import reverse

from apps.core import access


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    page: str                                  # název adresy stránky, kde kroky jsou
    allowed: Callable                          # (user) -> bool
    steps: Callable                            # (user) -> list[dict]
    skip: tuple = ()                           # názvy kroků, které má podrobněji jiná část


def _daily(user):
    from apps.core.daily import daily_steps

    return daily_steps(user)


def _workplace(user):
    from apps.core.workplace import workplace_steps

    return workplace_steps(user)


def _method(user):
    from apps.core import entrance
    from apps.core.workplace import method_steps

    return method_steps(user, outer=entrance.is_outer(), only_mine=True)


def _genetics(user):
    """Příprava genetiky pro toho, kdo ji dělá, a klienti pro toho, kdo je vidí."""
    from apps.genetics.setup_views import clients_step, setup_steps

    return (setup_steps(user) if _prepares_genes(user) else []) + clients_step(user)


def _sets_up(user) -> bool:
    return any(access.can(user, key) for key in ("settings_sports", "settings_tests", "articles"))


def _prepares_genes(user) -> bool:
    from apps.genetics import services

    return (access.manage(user) or services.may_manage_cards(user)
            or user.guaranteed_domains.exists())


def _genetics_allowed(user) -> bool:
    return _prepares_genes(user) or access.can(user, "genetics")


SECTIONS = (
    Section("dnes", "Dnes v laboratoři", "dashboard",
            lambda u: access.can(u, "measure") or access.can(u, "reports_draft"), _daily),
    # správce má metodiku ve stavu pracoviště (produkty, články, sporty); genetiku níž
    Section("pracoviste", "Nastavení pracoviště", "workplace", access.manage, _workplace,
            skip=("Genetika",)),
    # metodik: jeden další krok u svých produktů, články, které čekají, a sporty
    Section("metodika", "Metodika testování", "products",
            lambda u: not access.manage(u) and _sets_up(u), _method),
    Section("genetika", "Genetika", "genetics_home", _genetics_allowed, _genetics),
)

# Proč na kroku záleží – jedna věta pro člověka, který krok vidí poprvé.
# Klíč: (část, název kroku). Test hlídá, že každý krok věta má.
_PRODUCTS = ("Každá odpověď u výsledku je ve zprávě jedna věta: co číslo znamená, jestli je to "
             "hodně, nebo málo, jestli je změna skutečná a co doporučit.")
_ARTICLES = ("Co z článku potvrdíte, použijí zprávy – s odkazem na článek a větu, ze které to je.")
_SPORTS = ("Zpráva platí i bez toho; pro sport upřesníte, které testy se měří a co v něm rozhoduje.")

WHY = {
    ("dnes", "Kdo dnes přijde"): "Testovací den je místo, kam se zapisují hodnoty; bez něj "
                                 "není kam měřit ani z čeho udělat zprávu.",
    ("dnes", "Hodnoty"): "Zpráva, pravidla i grafy vycházejí z naměřených čísel – bez hodnot "
                         "není co vyhodnotit.",
    ("dnes", "Kontrola"): "Rozházené pokusy nebo číslo, které nesedí, se nejlíp opraví hned, "
                          "dokud je klient v laboratoři.",
    ("dnes", "Zprávy"): "Klient a trenér uvidí zprávu teprve, až ji zkontrolujete a vydáte.",
    ("dnes", "Předání"): "U zprávy pro lékaře se zapisuje, komu a kdy byla předána – je to "
                         "jediné místo, kde data opouštějí laboratoř.",
    ("dnes", "Na řadě"): "Opakované měření ve správném termínu ukáže, jestli se trénink "
                         "projevil.",
    ("pracoviste", "Kolegové"): "Každý má pracovat pod vlastním účtem – podle něj se řídí, "
                                "co vidí, a v historii je, kdo co udělal.",
    ("pracoviste", "Kdo za co odpovídá"): "Za co nikdo neodpovídá, nastavuje jen správce – "
                                         "metodik to ani neuvidí jako svůj úkol.",
    ("pracoviste", "Produkty"): _PRODUCTS,
    ("pracoviste", "Články"): _ARTICLES,
    ("pracoviste", "Sporty"): _SPORTS,
    ("pracoviste", "Přístroje a import"): "Soubor z přístroje ušetří ruční přepisování "
                                          "a chyby při něm.",
    ("pracoviste", "Objednávky"): "Klienti si o testování řeknou formulářem a termíny máte "
                                  "na jednom místě.",
    ("pracoviste", "Genetika"): "Genetická zpráva řekne jen to, co potvrdí garant; bez "
                                "přípravy ji nejde vydat.",
    ("pracoviste", "Klíče a model"): "Šifrovací klíče chrání jména a genotypy; jazykový model "
                                     "píše texty zpráv (bez něj se skládají z výsledků).",
    ("pracoviste", "Provoz a zálohy"): "Záloha je jediná cesta zpět, když se pokazí disk nebo "
                                       "někdo něco omylem smaže.",
    ("pracoviste", "Přístupy kolegů"): "Nový účet nic nevidí, dokud mu správce nenastaví, "
                                       "na co má vidět a co smí.",
    ("metodika", "Produkty"): _PRODUCTS,
    ("metodika", "Články"): _ARTICLES,
    ("metodika", "Sporty"): _SPORTS,
    ("genetika", "Kdo za geny odpovídá"): "Garant ručí za to, co zpráva o genu řekne; bez "
                                          "něj nikdo texty nepotvrdí a zpráva mlčí.",
    ("genetika", "Jak laboratoř píše výsledky"): "Stejný výsledek jde zapsat dvěma opačnými "
                                                 "způsoby; bez potvrzení by klient mohl "
                                                 "dostat opačný text.",
    ("genetika", "Co zpráva o genech řekne"): "Do zprávy se gen dostane, až garant potvrdí, "
                                              "co znamená jeho výsledek.",
    ("genetika", "Klienti"): "U každého klienta je vždy jen jeden další krok: souhlas, "
                             "výsledek z laboratoře, nebo zpráva.",
}


def why(section: str, title: str) -> str:
    return WHY.get((section, title), "")


def _target(url: str, page_url: str) -> tuple[str, str]:
    """(adresa, co na stránce zvýraznit): „#kotva“ patří ke stránce části."""
    if url.startswith("#"):
        return page_url + url, url
    if "#" in url:
        return url, "#" + url.split("#", 1)[1]
    return url, ""


def sections_for(user) -> list[Section]:
    if not access.is_lab(user):
        return []
    return [s for s in SECTIONS if s.allowed(user)]


def _files_to_explain(user) -> list[dict]:
    """Soubory, které laborant předal metodikovi: přístroj nebo test, který aplikace nezná."""
    from apps.core import entrance

    if entrance.is_outer() or not access.can(user, "settings_tests"):
        return []
    from apps.ingest.explain import to_explain

    return [{"title": f"Soubor {batch.raw_file.original_name} čeká na vysvětlení",
             "text": "Aplikace nezná přístroj nebo test, ze kterého je. Odpovíte na pár otázek "
                     "a soubor se načte.",
             "why": "Příště ho aplikace pozná sama a laboratoř nemusí nic opisovat.",
             "url": reverse("import_explain", args=[batch.pk]), "selector": "",
             "button": "Vysvětlit"}
            for batch in reversed(to_explain(user))]


def waiting_for(user) -> list[dict]:
    """
    Co čeká na tohoto člověka: soubory z neznámého přístroje, které mu předala laboratoř, a jako
    na garanta návrhy kolegů, upravené karty, pravidla s genotypem.
    """
    from django.db.models import Q

    from apps.genetics import answers
    from apps.genetics.models import GeneCard
    from apps.rules import souvislosti
    from apps.rules.models import Rule

    out = _files_to_explain(user)
    domains = list(user.guaranteed_domains.values_list("pk", flat=True))
    if not domains:
        return out
    for gene in answers.genes(user):
        if gene.variant.is_active and gene.proposals and gene.variant.domain_id in domains:
            out.append({
                "title": f"{gene.variant.topic}: návrh čeká na vás",
                "text": "Kolega navrhl, co má zpráva o genu říct. Potvrďte to, upravte, nebo "
                        "nechte původní.",
                "why": WHY[("genetika", "Co zpráva o genech řekne")],
                "url": gene.open_url, "selector": "", "button": "Rozhodnout"})
    for card in (GeneCard.objects.filter(status=GeneCard.Status.REVIEW,
                                         variant__domain_id__in=domains)
                 .select_related("variant").order_by("variant__gene")):
        out.append({
            "title": f"{card.variant.topic}: upravená odborná karta čeká na vás",
            "text": "Kolega upravil celou kartu genu; jako garant ji potvrdíte najednou ze "
                    "souhrnu.",
            "why": WHY[("genetika", "Co zpráva o genech řekne")],
            "url": reverse("genetics_review_summary", args=[card.pk]), "selector": "",
            "button": "Souhrn k potvrzení"})
    shared = Q(organization__isnull=True) | Q(organization=user.organization)
    for rule in (Rule.objects.filter(shared)
                 .exclude(status__in=[Rule.Status.REPLACED, Rule.Status.REJECTED])
                 .order_by("name")):
        if souvislosti.uses_genetics(rule.condition) and souvislosti.can_approve(rule, user):
            out.append({
                "title": f"Pravidlo s genotypem „{rule.name}“ čeká na vaše schválení",
                "text": "Pravidlo spojuje genotyp s měřením; nálezy dá až po schválení garantem.",
                "why": "Garant ručí za to, že text odpovídá kartě varianty a netvrdí nic "
                       "nepřípustného.",
                "url": reverse("rule_genetics", args=[rule.pk]), "selector": "#schvaleni",
                "button": "Ke schválení"})
    return out


def overview(user) -> dict:
    """
    Podklad panelu „Co teď“: co čeká na garanta a po částech nehotové kroky (povinné
    první, volitelné zvlášť). ``done`` = části, kde je vše hotové.
    """
    is_admin = access.manage(user)
    groups, done = [], []
    for section in sections_for(user):
        page_url = reverse(section.page)
        required, optional = [], []
        for step in section.steps(user):
            if step["done"] or step["title"] in section.skip:
                continue
            # krok, za který odpovídá někdo jiný: „čeká na“ místo tlačítka
            waits = step.get("mine") is False and not step["done"]
            blocked = (bool(step.get("admin_only")) and not is_admin) or waits
            url, selector = _target(step.get("url") or page_url, page_url)
            item = {
                "title": step["title"], "text": step["text"],
                "why": why(section.key, step["title"]), "count": step.get("count"),
                "url": "" if blocked else url, "selector": selector,
                "button": step.get("button") or "Otevřít",
                "blocked": (f"čeká na: {step.get('owner') or 'správce'}" if waits else
                            step.get("who") or "nastavuje správce") if blocked else "",
                "owner": "" if blocked else step.get("owner", ""),
            }
            (optional if step.get("optional") else required).append(item)
        if required or optional:
            groups.append({"key": section.key, "title": section.title, "url": page_url,
                           "required": required, "optional": optional})
        else:
            done.append(section.title)
    waiting = waiting_for(user)
    return {"waiting": waiting, "groups": groups, "done": done,
            "pending": len(waiting) + sum(len(g["required"]) for g in groups),
            "read_only": not groups and not done and not waiting}


def pending_titles(user) -> list[str]:
    """
    Stav nastavení pro jazykový model: názvy nehotových povinných kroků a jejich počty
    („Pravidla: Zdroje (3)“). Texty kroků se nepředávají – jen názvy a čísla.
    """
    data = overview(user)
    return [f"{g['title']}: {item['title']}" + (f" ({item['count']})" if item["count"] else "")
            for g in data["groups"] for item in g["required"]]
