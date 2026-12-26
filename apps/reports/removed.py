"""
Co z výsledků někdo z téhle zprávy vyřadil (docs/zpravy.md, Vyřadit ze zprávy).

Vyřadit jde celý **ukazatel** (klíč je jeho kód), jedno jeho **měření** – stranu, režim, rychlost
nebo segment (klíč „kód|strana/režim/rychlost/segment“) – a celý **test**. Platí jedno pravidlo:
co člověk vyřadí, zmizí z celé zprávy (karty, tabulky, grafy i podklady pro text) a nic jiného se
místo toho neukáže. Naměřené hodnoty zůstávají, jen v téhle zprávě nejsou.

Obecná věta („výsledky jsou stabilní“, „nikdo se nezhoršil“, „žádný výsledek nepřekročil
hranice“) smí ve zprávě stát, jen když platí i s tím, co někdo vyřadil. Podklady zprávy proto
nesou i nezkrácené seznamy (``context["everything"]``) a vyřazené řádky (``removed_rows``).
"""

from __future__ import annotations

REAL = {"better", "worse", "shift"}     # skutečná změna: zlepšení, zhoršení, posun (change_verdict)


def variant(qualifiers: dict | None, *, side: bool = True) -> str:
    """Které měření ukazatele to je; bez upřesnění prázdné. ``side=False`` = obě strany naráz."""
    q = qualifiers or {}
    where, speed = q.get("side") or "", q.get("speed")
    bits = ["" if not side or where == "B" else str(where), str(q.get("mode") or ""),
            "" if speed is None else f"{speed:g}", str(q.get("segment") or "")]
    return "/".join(bits) if any(bits) else ""


def qualifiers_of(text: str) -> dict:
    """Zpátky: „L/CON/60/“ → strana, režim, rychlost a segment (ValueError, když nesedí)."""
    side, mode, speed, segment = text.split("/", 3)
    return {"side": side, "mode": mode, "speed": float(speed) if speed else None,
            "segment": segment}


def key_of(metric, qualifiers: dict | None, *, side: bool = True) -> str:
    """Klíč k vyřazení: jedno měření, nebo (bez upřesnění) celý ukazatel."""
    found = variant(qualifiers, side=side)
    return f"{metric.code}|{found}" if found else metric.code


class Removed(set):
    """
    Kódy vyřazených ukazatelů; ``variants`` = klíče vyřazených jednotlivých měření,
    ``tests`` = kódy testů vyřazených celých.
    """

    def __init__(self, codes=(), variants=(), tests=()):
        super().__init__(codes)
        self.variants, self.tests = frozenset(variants), frozenset(tests)

    def __bool__(self) -> bool:
        return bool(len(self) or self.variants or self.tests)

    def covers(self, metric, qualifiers: dict | None = None) -> bool:
        """Je tohle měření vyřazené – samo, s oběma stranami, nebo s celým ukazatelem?"""
        if metric.code in self:
            return True
        return bool(self.variants) and bool(self.variants & {
            key_of(metric, qualifiers), key_of(metric, qualifiers, side=False)})

    def covers_sides(self, metric, qualifiers: dict | None = None) -> bool:
        """Srovnání stran: když je jedna z nich vyřazená, není co srovnávat."""
        return any(self.covers(metric, {**(qualifiers or {}), "side": side})
                   for side in ("", "L", "R"))


NOTHING = Removed()
