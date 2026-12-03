"""
Nápověda k sekcím stránky genové karty: po najetí myší na nadpis sekce (ikona ⓘ,
na tabletu ťuknutím) se ukáže, co sekce znamená, jestli a kde se dá upravit
a s čím v aplikaci souvisí.

Co a kde jde upravit, záleží na stavu karty (návrh a karta v revizi ano,
schválená a původní verze ne) a na roli – proto se text skládá tady a ne
natvrdo v šabloně (templates/genetics/_sekce_napoveda.html).
"""

from dataclasses import dataclass

from django.urls import reverse

from .card_steps import STEPS, TITLES
from .models import GeneCard


@dataclass(frozen=True)
class Section:
    co: str
    souvislosti: str
    druh: str = "krok"     # krok | kontrola | revize | interakce | podklady
    krok: str = ""         # krok průvodce kartou, kde se sekce upravuje
    pozn: str = ""         # doplněk k úpravě rozpracované karty
    text: str = ""         # úprava u sekcí, které se v průvodci neupravují


SECTIONS = {
    "kontrola": Section(
        druh="kontrola",
        co="Automatická kontrola karty. Položky „Blokuje schválení“ musí zmizet, než kartu "
           "garant schválí; „K doplnění“ schválení nebrání.",
        text="Sama se neupravuje – počítá se z obsahu karty. Položku opravíte v průvodci "
             "(tlačítko Upravit) nebo v",
        souvislosti="Schválit jde, až nic neblokuje. Stejné body ukazuje Revize krok za krokem "
                    "jako úkoly a krok 8 Kontrola a schválení."),
    "priority": Section(
        druh="podklady",
        co="Na co se má revize karty zaměřit – poznámka recenzenta z podkladů (Word).",
        text="V aplikaci ne – přišla s podklady při načtení karty.",
        souvislosti="Vodítko pro revizi a pro garanta; do zprávy nejde."),
    "biologie": Section(
        krok="gen",
        co="Co gen a varianta dělají v těle: vysvětlení pro klienta, odborný popis, účinek "
           "varianty a omezení interpretace (co z výsledku určit nejde).",
        pozn="Zápis varianty (dole) je v kroku 1 Varianta.",
        souvislosti="Vysvětlení pro klienta a omezení jdou do zprávy pro sportovce (omezení "
                    "doslova), odborný popis a účinek jen do zprávy pro lékaře. Značka [OVĚŘIT] "
                    "nebo [DOPLNIT] ve vysvětlení pro klienta nebo v omezení schválení blokuje."),
    "genotypy": Section(
        krok="genotypy",
        co="Text pro každý genotyp: co studie u genotypu popisují. U genotypu je i odborný "
           "text, populační frekvence a doporučení jen pro něj; dole doporučení pro všechny.",
        pozn="Doporučení jsou v kroku 4 Doporučení s důvody.",
        souvislosti="Text pro klienta jde do zprávy pro sportovce doslova – bez něj se genotyp "
                    "ve zprávě nevyhodnotí. Odborný text a frekvence (se zdrojem) jen pro lékaře. "
                    "Doporučení s důvodem „budoucí měření“ odkazuje na test z katalogu a ve zprávě "
                    "je mezi doporučenými měřeními."),
    "kontext": Section(
        krok="kontext",
        co="Scénáře: co karta doplní, když sportovec v dotazníku odpoví určitým způsobem – "
           "text pro každý genotyp zvlášť. Do zprávy jdou jen aktivní scénáře.",
        souvislosti="Otázky jsou z dotazníku ke genetickému vyšetření; odpověď sportovce vybere "
                    "text do zprávy. Odpověď genotyp nepotvrzuje ani nevyvrací; scénáře s měřením "
                    "jsou vypnuté – měření genotyp nepotvrzuje."),
    "interakce": Section(
        druh="interakce",
        co="Kombinace genotypů více variant (např. ACE a ACTN3) – z této i z jiných karet. "
           "Stav: hypotéza, schváleno, nebo zamítnuto.",
        text="Ano, i u schválené karty – kombinace nepatří k verzi karty: „upravit“ u kombinace "
             "nebo Nová kombinace; posuzuje správce v",
        souvislosti="Do zprávy se zatím nedostávají. S variantou mimo panel laboratoře kombinaci "
                    "vyhodnotit nejde. Přenáší se s genetikou do jiných instancí."),
    "dukazy": Section(
        krok="zdroje",
        co="Řádky E01…: co zdroje dokládají a s jakými omezeními (podklad) a co z toho smí "
           "zpráva tvrdit (Použití).",
        pozn="Řádky se značkou [OVĚŘIT] nebo [DOPLNIT] jsou i úkoly v Revizi krok za krokem "
             "(s návrhem AI).",
        souvislosti="Štítky [S1]… odkazují na Zdroje karty, řádek může mít článek z knihovny. "
                    "Do zprávy pro sportovce nejde, ve zprávě pro lékaře je jako tabulka. Značky "
                    "schválení neblokují, ale ve zprávě pro lékaře by zůstaly."),
    "vyroky": Section(
        krok="vyroky",
        co="Věty, které o této variantě nesmí zaznít (např. „jste rozený sprinter“). Navíc "
           "platí obecné výroky pro všechny karty.",
        pozn="Obecné výroky pro všechny karty tamtéž upravuje správce.",
        souvislosti="Aplikace je hlídá v textech karty (revize je hlásí jako blokující), "
                    "v souhrnu od modelu i v komentáři diagnostika."),
    "zdroje": Section(
        krok="zdroje",
        co="Literatura karty se štítky S1, S2…; každé tvrzení v kartě má mít zdroj.",
        pozn="Nový zdroj umí navrhnout i AI v revizi – přijde jako „k ověření“.",
        souvislosti="Štítky [S1] používají texty karty a řádky důkazů. Napojený článek je "
                    "v Knihovně článků. Ve zprávě jsou zdroje v části Omezení interpretace "
                    "a použité zdroje."),
    "revize": Section(
        druh="revize",
        co="Historie revize: sporná místa z podkladů s návrhem a rozhodnutím (ponechat / "
           "upravit / vyřadit) a každá změna textu z revize krok za krokem, i vrácená.",
        text="Rozhoduje se v",
        pozn="Nebo v kroku 8 Kontrola a schválení; rozhodnutí jde vrátit v Souhrnu karty.",
        souvislosti="Nerozhodnutý záznam blokuje schválení. Garant rozhodnutí vidí v Souhrnu "
                    "karty; přenáší se s kartou."),
    "zmeny": Section(
        druh="podklady",
        co="Co se v této verzi změnilo proti předchozí – shrnutí z podkladů (Word).",
        text="V aplikaci ne – přišlo s podklady. Změny v aplikaci zapisují revizní záznamy.",
        souvislosti="Do zprávy nejde. Co se změnilo v textech pro klienta, ukazuje Souhrn karty."),
    "poznamka": Section(
        druh="podklady",
        co="Co se při načtení karty z podkladů nevešlo jinam (např. poznámky z hlavičky "
           "dokumentu).",
        text="V aplikaci ne – je to záznam z načtení podkladů.",
        souvislosti="Jen pro informaci autorům; do zprávy nejde."),
}

LOCKED = {
    GeneCard.Status.ORIGINAL: "je to původní znění z podkladů, jen ke čtení.",
    GeneCard.Status.APPROVED: "schválená verze je neměnná.",
    GeneCard.Status.SUPERSEDED: "tuto verzi už nahradila novější.",
    GeneCard.Status.RETIRED: "vyřazená verze se neupravuje.",
}


def for_card(card, *, may_edit: bool, working=None) -> dict[str, dict]:
    """Nápověda ke všem sekcím karty: co to je, úprava (text, odkaz, doplněk), souvislosti."""
    return {key: {"co": s.co, "souvislosti": s.souvislosti,
                  **_editing(card, s, may_edit=may_edit, working=working)}
            for key, s in SECTIONS.items()}


def _editing(card, section: Section, *, may_edit: bool, working) -> dict:
    if section.druh == "podklady":
        return {"upravit": section.text}
    if not may_edit:
        return {"upravit": "Vy ne – upravuje správce, garant oblasti nebo metodik, kterého "
                           "správce pro oblast určil (Kolegové → Přístup)."}
    if section.druh == "interakce":
        return {"upravit": section.text, "odkaz": reverse("genetics_interactions"),
                "odkaz_text": "Interakcích variant"}
    if card.is_editable:
        if section.druh in ("kontrola", "revize"):
            return {"upravit": section.text, "pozn": section.pozn,
                    "odkaz": reverse("genetics_review_task", args=[card.pk]),
                    "odkaz_text": "Revizi krok za krokem"}
        return {"upravit": "Ano –", "pozn": section.pozn,
                "odkaz": reverse("genetics_card_step", args=[card.pk, section.krok]),
                "odkaz_text": f"krok {STEPS.index(section.krok) + 1} {TITLES[section.krok]}"}
    reason = LOCKED.get(card.status, "tato verze se neupravuje.")
    if working is not None and working.pk != card.pk:
        return {"upravit": f"Tato verze ne – {reason} Upravuje se rozpracovaná verze",
                "odkaz": reverse("genetics_card", args=[working.pk]),
                "odkaz_text": f"v{working.version}"}
    if card.status == GeneCard.Status.RETIRED:
        return {"upravit": f"Ne – {reason}"}
    return {"upravit": f"Tato verze ne – {reason} Změna jde jen v nové verzi: tlačítko "
                       "Nová verze k revizi nahoře."}
