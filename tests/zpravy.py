"""Společné pro testy zpráv: podrobná podoba a formulář stránky zprávy."""

import re

from django.urls import reverse

from apps.reports import advice, markup, readers, services


def podrobna(report):
    """Jako zaškrtnuté „Podrobná zpráva i pro klienta a trenéra“: všechny tabulky a kapitoly."""
    readers.set_detailed(report, True)
    return report


def formular(report, **pole) -> dict:
    """
    Formulář stránky zprávy, jak ho odešle prohlížeč: texty, zaškrtnutá doporučení a čtenáři.
    Co je v ``pole``, to test změnil.
    """
    report.refresh_from_db()
    data = {"formular": "1", "summary": report.summary, "custom_note": report.custom_note}
    if not report.is_genetic:
        context = services.report_context(report)
        data["rada"] = [o["klic"] for o in advice.offers(report, context) if o["on"]]
        data["komu"] = [o["value"] for o in readers.options(report) if o["on"]]
        if readers.is_detailed(report):
            data["podrobna"] = "1"
    return {**data, **pole}


# --- stránka zprávy v prohlížeči ------------------------------------------------------------------

class Stranka:
    """
    Stránka zprávy tak, jak s ní pracuje prohlížeč (static/js/zprava.js): všechno se ukládá
    jednou adresou a kliká se přímo ve zprávě. ``pro`` = čí podoba je vpravo vidět.
    """

    def __init__(self, client, report, pro: str = "sportovec"):
        self.client, self.report, self.pro = client, report, pro
        self.tym = bool(getattr(report, "is_team", False))
        self.adresa = reverse("team_report_edit" if self.tym else "report_edit", args=[report.pk])
        self.nahled = reverse("team_report_preview" if self.tym else "report_preview",
                              args=[report.pk])

    def uprav(self, akce: str, *, stav: int = 200, **data) -> dict:
        """Jedna úprava; vrací stav stránky, který by se propsal do formuláře."""
        response = self.client.post(self.adresa, {"akce": akce, "pro": self.pro, **data})
        assert response.status_code == stav, (response.status_code, response.content.decode()[:300])
        self.report.refresh_from_db()
        return response.json()

    def odmitne(self, akce: str, **data) -> str:
        return self.uprav(akce, stav=409, **data)["chyba"]

    def zprava(self, *, pro: str = "", tisk: bool = False, upravy: bool = True) -> str:
        pro = pro or self.pro
        zive = "" if tisk or pro == "lekar" else "&zive=1"
        response = self.client.get(f"{self.nahled}?pro={pro}{zive}{'&upravy=1' if upravy else ''}")
        assert response.status_code == 200
        return response.content.decode()

    def jednotka(self, text: str, *, druh: str = "", **kde) -> dict:
        """Na co se ve zprávě klikne, aby se upravil text obsahující ``text``."""
        html = self.zprava(**kde)
        nalezene = [n for n in prvky(html) if "data-u" in n.attrs
                    and text in text_prvku(html, n) and druh in ("", n.attrs["data-u"])]
        assert nalezene, f"„{text}“ ve zprávě na kliknutí není"
        node = min(nalezene, key=lambda n: n.close - n.open_end)
        ted = text_prvku(html, node)
        return {"druh": node.attrs["data-u"], "klic": node.attrs.get("data-klic", ""), "text": ted,
                "puvodni": node.attrs.get("data-puvodni") or ted, "znacky": node.attrs}

    def prepis(self, text: str, nove: str, *, jen: bool = False, stav: int = 200, **kde) -> dict:
        """Klik na text, nové znění, Uložit."""
        u = self.jednotka(text, **kde)
        return self.uprav("prepsat", stav=stav, druh=u["druh"], klic=u["klic"], text=nove,
                          puvodni=u["puvodni"], jen="1" if jen else "")

    def skryj(self, text: str, *, jen: bool = False, **kde) -> dict:
        u = self.jednotka(text, **kde)
        return self.vyrad(u["druh"], u["klic"], puvodni=u["puvodni"], jen=jen)

    def vyrad(self, druh: str, klic: str, *, jen: bool = False, stav: int = 200, **data) -> dict:
        """Křížek: část, výsledek, test, graf, řádek tabulky nebo klient pryč ze zprávy."""
        return self.uprav("vyradit", stav=stav, druh=druh, klic=klic, jen="1" if jen else "",
                          **data)

    def krizky(self, **kde) -> dict:
        """Co má ve zprávě křížek: {(druh, klíč): název}."""
        return {(n.attrs["data-vyradit"], n.attrs["data-klic"]): n.attrs["data-nazev"]
                for n in prvky(self.zprava(**kde)) if "data-vyradit" in n.attrs}

    def casti(self, **kde) -> list[tuple[str, str]]:
        """Části zprávy v pořadí: (id, nadpis bez čísla kapitoly)."""
        html = self.zprava(**kde)
        return [(n.attrs["data-klic"], re.sub(r"^\d+\.\s+", "", text_prvku(html, n)))
                for n in prvky(html) if n.attrs.get("data-u") == "cast"]

    def cast(self, nadpis: str, **kde) -> str:
        return next(klic for klic, jmeno in self.casti(**kde) if jmeno == nadpis)


def text_prvku(html: str, node) -> str:
    """Text prvku bez křížku – stejně ho čte skript stránky."""
    return markup.plain(re.sub(r"<button[^>]*data-vyradit.*?</button>", "",
                               html[node.open_end:node.close]))


def prvky(html: str) -> list:
    """Všechny prvky vykreslené zprávy v pořadí."""
    out = []

    def projdi(node):
        for child in node.children:
            if child.tag != "#":
                out.append(child)
            projdi(child)

    projdi(markup._Tree(html).root)
    return out


def neklikaci_texty(html: str) -> list[str]:
    """Texty zprávy, na které se kliknout nedá – kromě tlačítek a kreseb žádné být nemají."""
    vynechat = {"svg", "script", "style", "head", "button", "summary", "title"}
    out = []

    def projdi(node, v_grafu=False):
        position = node.open_end
        for child in node.children:
            kus(html[position:child.start])
            position = child.end
            graf = v_grafu or "data-klic-prvku" in child.attrs       # legenda = klik na graf
            hotovo = (child.tag in vynechat or "data-u" in child.attrs
                      or (graf and "data-bez-uprav" in child.attrs)
                      or {"u-skryto", "u-pridat"} & child.css)
            if child.tag != "#" and not hotovo:
                projdi(child, graf)
        kus(html[position:node.close])

    def kus(raw):
        text = markup.plain(raw)
        if re.search(r"\w", text):
            out.append(text)

    body = next(n for n in prvky(html) if n.tag == "body")
    projdi(body)
    return out
