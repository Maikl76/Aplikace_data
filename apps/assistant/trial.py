"""
Zkouška hledání v nápovědě na sadách zkušebních otázek (apps.assistant.trial_questions).

``measure`` řekne, u kolika otázek je správná pasáž první, do tří a kde se nenašlo nic –
buď jen hledáním podle slov (tak odpovídá asistentka bez jazykového modelu), nebo i
s výběrem časté otázky modelem (tak vznikají pasáže pro odpověď, když model běží).
Nic se přitom neukládá a o sportovcích se nic nikam neposílá: model dostane jen zkušební
otázku a znění častých otázek z nápovědy.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import answer, knowledge


@dataclass
class Result:
    total: int = 0
    first: int = 0              # správná pasáž je první
    top3: int = 0               # … nebo aspoň mezi prvními třemi
    nothing: int = 0            # nenašlo se nic
    calls: int = 0              # kolikrát vybíral model (hledání si nebylo jisté)
    seconds: float = 0.0        # kolik času model výběrem strávil
    misses: list = field(default_factory=list)      # (otázka, pořadí správné nebo 0, nadpisy)

    def share(self, count: int) -> int:
        return round(100 * count / self.total) if self.total else 0


def rank(found, gold) -> int:
    """Pořadí první pasáže, jejíž nadpis obsahuje některou z očekávaných částí (0 = žádná)."""
    n = knowledge.normalize
    return next((i for i, p in enumerate(found, start=1)
                 if any(n(part) in n(p.heading) for part in gold)), 0)


def measure(questions, *, model: bool = False) -> Result:
    result = Result(total=len(questions))
    for text, gold in questions:
        found = knowledge.search(text, limit=answer.MAX_PASSAGES)
        if model:
            if not found or not knowledge.confident(text, found[0]):
                result.calls += 1
            found, _, seconds = answer.with_picked(text, found)
            result.seconds += seconds
        place = rank(found, gold)
        result.first += place == 1
        result.top3 += 0 < place <= 3
        result.nothing += not found
        if place != 1:
            result.misses.append((text, place, [p.heading for p in found[:3]]))
    return result
