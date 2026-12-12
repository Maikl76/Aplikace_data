"""
Asistentka – „Co teď“: další kroky napříč aplikací pro přihlášený účet.

Nic nového se tu nepočítá: skládají se kroky, které už jednotlivé části aplikace
počítají z dat (apps/core/steps.py – denní režim, stav pracoviště, metodika, normy,
pravidla, dotazníky, genetika), a přidává se k nim věta **proč** na tom záleží.
Bez jazykového modelu – asistentka si tu nic nevymyslí.

Která část se komu ukáže, řídí oprávnění účtu (apps.core.access). Krok „nastavuje
správce“ vidí ostatní bez tlačítka. Texty kroků jsou počty a názvy z nastavení;
o konkrétních sportovcích tu nic není.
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


def _catalog(user):
    from apps.catalog.steps import catalog_steps

    return catalog_steps(user)


def _norms(user):
    from apps.catalog.steps import norm_steps

    return norm_steps(user)


def _questionnaires(user):
    from apps.catalog.steps import questionnaire_steps

    return questionnaire_steps(user)


def _rules(user):
    from apps.rules.steps import rule_steps

    return rule_steps(user)


def _genetics(user):
    from apps.genetics.setup_views import setup_steps

    return setup_steps(user)


def _demands(user):
    from apps.catalog.demands import overview_steps

    return overview_steps(user)


def _sets_up(user) -> bool:
    return access.can(user, "settings_sports") or access.can(user, "settings_tests")


def _genetics_allowed(user) -> bool:
    from apps.genetics import services

    return (access.manage(user) or services.may_manage_cards(user)
            or user.guaranteed_domains.exists())


SECTIONS = (
    Section("dnes", "Dnes v laboratoři", "dashboard",
            lambda u: access.can(u, "measure") or access.can(u, "reports_draft"), _daily),
    # správce má metodiku ve stavu pracoviště; normy, pravidla a genetiku podrobně níž
    Section("pracoviste", "Nastavení pracoviště", "workplace", access.manage, _workplace,
            skip=("Normy a pravidla", "Genetika")),
    Section("metodika", "Metodika testování", "sport_list",
            lambda u: not access.manage(u) and _sets_up(u), _catalog,
            skip=("Normy a pravidla",)),
    Section("normy", "Normy", "norms_settings", _sets_up, _norms, skip=("Pravidla",)),
    Section("pravidla", "Pravidla", "rules_settings",
            lambda u: access.can(u, "settings_sports"), _rules),
    Section("naroky", "Nároky sportu", "sport_demands",
            lambda u: access.can(u, "settings_sports"), _demands),
    Section("dotazniky", "Dotazníky", "questionnaires_settings",
            lambda u: access.can(u, "settings_sports"), _questionnaires),
    Section("genetika", "Genetika", "genetics_home", _genetics_allowed, _genetics),
)

# Proč na kroku záleží – jedna věta pro člověka, který krok vidí poprvé.
# Klíč: (část, název kroku). Test hlídá, že každý krok věta má.
_BATTERY = "Baterie říká, které testy se u sportu dělají; testovací den se podle ní předvyplní."
_KEY = ("Klíčový ukazatel je hlavní číslo testu – ukazuje se ve zprávě a v přehledech "
        "a hlídají se u něj změny.")
_MDC = ("MDC je nejmenší změna, kterou jde odlišit od chyby měření; bez ní zpráva neřekne, "
        "jestli jde o skutečné zlepšení.")
_NORMS = ("Norma řekne, jak si sportovec stojí vůči srovnatelné skupině; pravidlo z čísel "
          "udělá nález a doporučení.")

WHY = {
    ("dnes", "Kdo dnes přijde"): "Testovací den je místo, kam se zapisují hodnoty; bez něj "
                                 "není kam měřit ani z čeho udělat zprávu.",
    ("dnes", "Hodnoty"): "Zpráva, pravidla i grafy vycházejí z naměřených čísel – bez hodnot "
                         "není co vyhodnotit.",
    ("dnes", "Kontrola"): "Nestabilní pokus nebo hodnota mimo rozsah se nejlíp opraví hned, "
                          "dokud je sportovec v laboratoři.",
    ("dnes", "Zprávy"): "Koncept je jen návrh; sportovec a trenér uvidí zprávu až po kontrole "
                        "a vydání.",
    ("dnes", "Předání"): "U zprávy pro lékaře se zapisuje, komu a kdy byla předána – je to "
                         "jediné místo, kde data opouštějí laboratoř.",
    ("dnes", "Na řadě"): "Opakované měření ve správném termínu ukáže, jestli se trénink "
                         "projevil.",
    ("pracoviste", "Kolegové"): "Každý má pracovat pod vlastním účtem – podle něj se řídí, "
                                "co vidí, a v historii je, kdo co udělal.",
    ("pracoviste", "Zaměření a baterie"): _BATTERY,
    ("pracoviste", "Testy a klíčové ukazatele"): _KEY,
    ("pracoviste", "Klíčové ukazatele"): _KEY,
    ("pracoviste", "MDC u klíčových ukazatelů"): _MDC,
    ("pracoviste", "Přístroje a import"): "Import z exportu přístroje ušetří ruční "
                                          "přepisování a chyby při něm.",
    ("pracoviste", "Normy a pravidla"): _NORMS,
    ("pracoviste", "Objednávky"): "Klienti si o testování řeknou formulářem a termíny máte "
                                  "na jednom místě.",
    ("pracoviste", "Genetika"): "Do genetické zprávy smí jen schválené genové karty; bez "
                                "nastavení ji nejde vydat.",
    ("pracoviste", "Klíče a model"): "Šifrovací klíče chrání jména a genotypy; jazykový model "
                                     "píše souhrny zpráv (bez něj je píše šablona).",
    ("pracoviste", "Provoz a zálohy"): "Záloha je jediná cesta zpět, když se pokazí disk nebo "
                                       "někdo něco omylem smaže.",
    ("pracoviste", "Přístupy kolegů"): "Nový účet nic nevidí, dokud mu správce nenastaví, "
                                       "na co má vidět a co smí.",
    ("metodika", "Sporty a zaměření"): "Sport nebo zaměření určuje baterii testů, normy "
                                       "a pravidla, které se u sportovce použijí.",
    ("metodika", "Baterie testů"): _BATTERY,
    ("metodika", "Klíčové ukazatele"): _KEY,
    ("metodika", "Testy a klíčové ukazatele"): _KEY,
    ("metodika", "MDC u klíčových ukazatelů"): _MDC,
    ("metodika", "Normy a pravidla"): _NORMS,
    ("metodika", "Popisy pro klienta"): "Popis vysvětlí sportovci ve zprávě a v portálu, co "
                                        "číslo znamená; bez něj uvidí jen hodnotu.",
    ("normy", "Normy u klíčových ukazatelů"): "S normou zpráva ukáže, kde sportovec leží vůči "
                                              "referenční skupině; bez ní jen samotné číslo.",
    ("normy", "Hodnoty"): "Norma bez průměru a směrodatné odchylky (nebo percentilů) se "
                          "k porovnání nedá použít.",
    ("normy", "Zdroje"): "U každé normy má být vidět, odkud je – zpráva zdroj uvádí pod "
                         "tabulkou.",
    ("normy", "Pravidla"): "Pravidla dělají z čísel nálezy a doporučení do zprávy.",
    ("pravidla", "Platná pravidla"): "Nálezy a doporučení ve zprávě vznikají jen z platných "
                                     "(zapnutých) pravidel.",
    ("pravidla", "Zápis"): "Pravidlo se špatným zápisem se při vyhodnocení přeskočí – ve "
                           "zprávě by nález chyběl.",
    ("pravidla", "Zdroje"): "Článek u pravidla dokládá, odkud práh je; zpráva ho u nálezu "
                            "cituje.",
    ("pravidla", "Zkouška na datech"): "Zkouška ukáže, u kterých dnů pravidlo sedí a proč "
                                       "jinde ne – dřív, než se dostane do zpráv.",
    ("naroky", "Nároky sportu"): "Bez nároků sportu zpráva jen konstatuje, co se naměřilo; "
                                 "s nimi řekne, co je silná stránka, kde je rezerva a čemu "
                                 "se věnovat.",
    ("naroky", "Návrhy nároků"): "Do zpráv jdou jen schválené nároky – návrh čeká na "
                                 "metodika sportu.",
    ("naroky", "Poznatky z článků"): "Schválený poznatek dá zprávě větu, proč na schopnosti "
                                     "záleží, a směr tréninku tam, kde má sportovec rezervu.",
    ("dotazniky", "Dotazníky"): "Dotazník zachytí to, co přístroj nezměří – únavu, spánek, "
                                "vnímané úsilí.",
    ("dotazniky", "Otázky"): "Neúplná otázka se sportovci neukáže správně a odpověď se nedá "
                             "vyhodnotit.",
    ("dotazniky", "Vyplnění"): "Odpovědi jdou do semaforu připravenosti a do zprávy.",
    ("genetika", "Oblasti a garanti"): "Garant oblasti ručí za texty karet a schvaluje je; "
                                       "bez garanta kartu nejde schválit.",
    ("genetika", "Genové karty"): "Karta říká, co se o variantě smí sportovci napsat; bez "
                                  "karty se genotyp ve zprávě nevykládá.",
    ("genetika", "Panel a laboratoř"): "Panel určuje, které varianty laboratoř vyšetřuje "
                                       "a jak zapisuje genotypy.",
    ("genetika", "Revize a schválení karet"): "Do zprávy jde jen schválená karta – revize "
                                              "hlídá, že text odpovídá zdrojům.",
    ("genetika", "Interakce variant"): "Kombinace variant se zapisují zvlášť, aby je zpráva "
                                       "nevykládala jako jistotu.",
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


def waiting_for(user) -> list[dict]:
    """Co čeká na tohoto člověka jako garanta genetické oblasti (karty a pravidla s genotypem)."""
    from django.db.models import Q

    from apps.genetics.models import GeneCard
    from apps.rules import souvislosti
    from apps.rules.models import Rule

    domains = list(user.guaranteed_domains.values_list("pk", flat=True))
    if not domains:
        return []
    out = []
    for card in (GeneCard.objects.filter(status=GeneCard.Status.REVIEW,
                                         variant__domain_id__in=domains)
                 .select_related("variant").order_by("variant__gene")):
        out.append({
            "title": f"Karta {card.variant.gene} v{card.version} čeká na vaše schválení",
            "text": "Revize je hotová; jako garant oblasti kartu schvalujete ze souhrnu.",
            "why": WHY[("genetika", "Revize a schválení karet")],
            "url": reverse("genetics_review_summary", args=[card.pk]), "selector": "",
            "button": "Souhrn ke schválení"})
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
            blocked = bool(step.get("admin_only")) and not is_admin
            url, selector = _target(step.get("url") or page_url, page_url)
            item = {
                "title": step["title"], "text": step["text"],
                "why": why(section.key, step["title"]), "count": step.get("count"),
                "url": "" if blocked else url, "selector": selector,
                "button": step.get("button") or "Otevřít",
                "blocked": step.get("who") or "nastavuje správce" if blocked else "",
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
