"""
Znění textů genové karty pro čtenáře.

Texty v kartě nesou pracovní značky: ``[S3]`` je zdroj S3 karty, ``[S3, OVĚŘIT]`` věta, kterou
zatím nikdo neporovnal se zdrojem, ``[DOPLNIT …]`` údaj, který ve větě chybí. Klient nesmí vidět
žádnou z nich a první věta „Byl zjištěn genotyp …“ mu neřekne nic, co nemá v nadpisu. Lékař
dostane místo štítku zdroje jeho číslo ze seznamu na konci zprávy.

Neověřená věta se klientovi neukáže, dokud ji garant nepotvrdí (apps/genetics/answers.py);
větu, ve které chybí údaj, potvrdit nejde – vynechá se, nebo ji někdo přepíše.
"""

import re
from dataclasses import dataclass

MARKER = re.compile(r"\[[^\]]*\b(OVĚŘIT|DOPLNIT)\b[^\]]*\]")
LABEL = re.compile(r"S\d+")
LABELS = re.compile(r"\s*\[\s*S\d+(?:\s*,\s*S\d+)*\s*\]")
# „Byl zjištěn genotyp CT (RX) varianty ACTN3 rs1815739.“ – jen když věta nic dalšího neříká
INTRO = re.compile(r"^\s*Byl zjištěn genotyp\s+\S+(?:\s+\([^)]*\))?\s+varianty\s+\S+\s+rs\d+"
                   r"(?:\s+\([^)]*\))*\s*\.\s+(?=\S)")
SENTENCE = re.compile(r"(?<=[.!?…])\s+")
# Po zkratce věta nekončí („např. konsenzus“, „Ma et al. 2013“).
ABBREVIATIONS = {"např", "tj", "tzv", "resp", "č", "s", "obr", "min", "max", "cca", "aj", "mj",
                 "př", "vs", "al", "tab", "str", "vyd", "roč", "sv"}


def sentences(paragraph: str) -> list[str]:
    """Věty odstavce; značky [OVĚŘIT …] zůstanou celé, i když obsahují tečku."""
    markers = []

    def hide(match):
        markers.append(match.group(0))
        return f"\x00{len(markers) - 1}\x00"

    text = MARKER.sub(hide, paragraph or "")
    out, start = [], 0
    for match in SENTENCE.finditer(text):
        word = re.search(r"(\w+)\.$", text[start:match.start()])
        if word and word.group(1).lower() in ABBREVIATIONS:
            continue
        following = text[match.end():match.end() + 1]
        if word and word.group(1).isdigit() and (following.islower() or following.isdigit()):
            continue                          # „diabetu 2. typu“, „do 31. 10. 2012“
        out.append(text[start:match.start()])
        start = match.end()
    out.append(text[start:])
    return [re.sub(r"\x00(\d+)\x00", lambda m: markers[int(m.group(1))], s) for s in out]


def tidy(text: str) -> str:
    """Bez dvojitých mezer a mezer před interpunkcí, které po značkách zůstanou."""
    out = re.sub(r"[ \t]{2,}", " ", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    return re.sub(r"[ \t]*\n[ \t]*", "\n", out).strip()


def strip_markers(text: str) -> str:
    """„[S3, OVĚŘIT]“ → „[S3]“, „[OVĚŘIT …]“ pryč – štítky zdrojů zůstanou."""
    def keep_labels(match):
        labels = [p.strip() for p in match.group(0)[1:-1].split(",")
                  if re.fullmatch(r"\s*S\d+\s*", p)]
        return f"[{', '.join(labels)}]" if labels else ""

    out = MARKER.sub(keep_labels, text or "")
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", out)).strip()


def client(text: str) -> str:
    """Znění pro klienta: bez značek, štítků zdrojů a úvodní věty o zjištěném genotypu."""
    out = LABELS.sub("", strip_markers(text))
    return tidy(INTRO.sub("", out, count=1))


@dataclass(frozen=True)
class Sentence:
    raw: str
    text: str                     # znění pro klienta
    check: bool = False           # nikdo ji neporovnal se zdrojem
    missing: str = ""             # údaj, který ve větě chybí
    labels: tuple = ()            # štítky zdrojů, o které se opírá

    @property
    def flagged(self) -> bool:
        return self.check or bool(self.missing)


def _sentence(raw: str) -> Sentence:
    check, missing = False, ""
    for match in MARKER.finditer(raw):
        body = match.group(0)[1:-1]
        note = body.partition("DOPLNIT")[2].strip(" :–-")
        if match.group(1) == "DOPLNIT" and not note.lower().startswith("zdroj"):
            missing = note or "údaj"
        else:
            check = True
    labels = [label for bracket in re.findall(r"\[[^\]]*\]", raw) for label in LABEL.findall(bracket)]
    return Sentence(raw=raw, text=tidy(LABELS.sub("", strip_markers(raw))), check=check,
                    missing=missing, labels=tuple(dict.fromkeys(labels)))


def paragraphs(text: str) -> list[list[Sentence]]:
    """
    Odstavce po větách. Štítek nebo značka až za tečkou („… vhodný sport. [S3]“) patří k větě
    před ní; úvodní věta o zjištěném genotypu se vynechá.
    """
    out = []
    for number, paragraph in enumerate((text or "").replace("\r\n", "\n").split("\n")):
        groups: list[str] = []
        for piece in sentences(paragraph):
            if not piece.strip():
                continue
            if groups and not _sentence(piece).text:
                groups[-1] = f"{groups[-1]} {piece.strip()}"
            else:
                groups.append(piece.strip())
        rows = [_sentence(g) for g in groups]
        if number == 0 and len(rows) > 1 and INTRO.match(rows[0].text + " x"):
            rows = rows[1:]
        if rows:
            out.append(rows)
    return out


def flagged(text: str) -> list[Sentence]:
    """Věty, které před použitím potřebují potvrdit, přepsat, nebo vynechat."""
    return [s for paragraph in paragraphs(text) for s in paragraph if s.flagged]


def confirmed(text: str, *, drop: bool = False) -> str:
    """
    Znění po potvrzení garantem: značky k ověření pryč (štítek zdroje zůstane), věty s chybějícím
    údajem vynechané. ``drop`` = vynechat i věty, které nikdo neporovnal se zdrojem.
    """
    rows = []
    for paragraph in paragraphs(text):
        kept = [strip_markers(s.raw) for s in paragraph
                if not s.missing and not (drop and s.check)]
        if kept:
            rows.append(" ".join(kept))
    return tidy("\n".join(rows))


def shown(text: str) -> str:
    """Co by klient četl po potvrzení – tím se předvyplní políčko k přepsání."""
    return client(confirmed(text))


def to_complete(text: str) -> str:
    """Znění k doplnění: místo chybějícího údaje tři tečky („rozmezí dávek jsou …; vyšší“)."""
    def dots(match):
        return "…" if _sentence(match.group(0)).missing else match.group(0)

    return client(MARKER.sub(dots, text or ""))


def missing(text: str) -> str:
    """Co ve znění chybí (první chybějící údaj); prázdné = nic."""
    return next((s.missing for s in flagged(text) if s.missing), "")


def doctor(text: str, numbers: dict | None = None) -> str:
    """Znění pro lékaře: jen ověřené věty, štítky zdrojů jako čísla ze seznamu ve zprávě."""
    numbers = numbers or {}

    def number(match):
        found = [str(numbers[label]) for label in LABEL.findall(match.group(0)) if label in numbers]
        return f" [{', '.join(dict.fromkeys(found))}]" if found else ""

    return tidy(LABELS.sub(number, confirmed(text, drop=True)))
