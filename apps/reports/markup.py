"""
Úpravy přímo ve zprávě (docs/zpravy.md, „Klikněte na cokoliv, co chcete změnit“).

Upravit jde každá věta, nadpis, výsledek i část, ve všech podobách zprávy stejně. Proto se
úpravy neváží na jednotlivé šablony, ale na **vykreslenou zprávu**: tenhle modul v ní najde
souvislé texty (odstavec, položka seznamu, buňka, popisek) a každému dá klíč. Klíč = část
zprávy, kotva (čeho se text týká, třeba ukazatel) a otisk původního znění – úprava tedy platí
v živé verzi, v tisku i v PDF a jen dokud se nezměnilo, co říká aplikace. Po opravě hodnoty
se tak ve zprávě neobjeví stará čísla.

Texty, které mají v aplikaci vlastní význam (To hlavní, doporučení, nález, popis ukazatele,
naměřené číslo), si šablona označí sama (``data-u``, ``data-klic``) a upravují se u zdroje
(apps.reports.edits).

Dvě podoby téhož:

- **hotová zpráva** (portál, tisk, PDF, vydání): úpravy se propíšou a značky zmizí;
- **k úpravám** (náhled na stránce zprávy): texty dostanou značku, na kterou se kliká, skryté
  se ukážou jako tenký řádek s tlačítkem Vrátit a mezi částmi je místo k přidání.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, replace
from html import escape, unescape
from html.parser import HTMLParser

SENTENCE, ELEMENT = "veta", "prvek"        # úpravy, které umí jen tenhle modul

INLINE = {"a", "abbr", "b", "br", "code", "em", "i", "mark", "small", "span", "strong", "sub",
          "sup", "time", "u", "wbr"}
SKIP = {"svg", "script", "style", "template", "noscript", "button", "select", "textarea",
        "iframe", "summary", "head"}
VOID = {"br", "img", "hr", "input", "meta", "link", "wbr", "col", "source"}
OWN_TEXT = {"u-text", "zz-duvod", "kr-duvod", "zavaznost"}         # vlastní text uvnitř jiného
# části, jejichž texty se ve zprávě nepřepisují: proč, říká okénko na stránce zprávy
FIXED = {"dolozka": "pevne", "citace": "zdroje", "genetika": "karty", "qr": "pevne",
         "hlavicka": "karta", "obdobi_hlavicka": "karta", "tym_hlavicka": "karta"}

CLIENT = "klient"                  # řádek týmové tabulky: údaje jsou u měření klienta
NOT_RESULT = {"", CLIENT, "zony"}

MARKS = re.compile(r' data-(?:u|klic|beh|kotva|prvek|nazev|cislo|upraveno|bez-uprav|jen|nadpis|otisk)(?:="[^"]*")?')
COMMENTS = re.compile(r"<!--/?cast[^>]*-->")
OPENING = re.compile(r"cast (\S+) (\S+)")
SVG = re.compile(r"<svg\b.*?</svg>", re.S)
TAG = re.compile(r"<[^>]*>")
BR = re.compile(r"<br\s*/?>\n?", re.I)


# --- text a jeho klíč ------------------------------------------------------------------------

def plain(fragment: str) -> str:
    """Text, jak ho čtenář vidí: bez značek, zalomení řádku zůstane."""
    flat = re.sub(r"\s+", " ", BR.sub("\x00", fragment).replace("\n", " "))
    text = unescape(TAG.sub("", flat)).replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\x00")).strip()


NAMED = {"nazev"}                 # otisky dané šablonou (název zprávy)


def digest(text: str) -> str:
    return hashlib.sha1(" ".join(text.split()).encode()).hexdigest()[:12]


def mark_of(key: str) -> str:
    """Otisk původního znění z klíče „část|kotva|otisk“; kotva smí mít svislítka i uvnitř."""
    bits = key.split("|")
    if len(bits) < 3:
        return ""
    return bits[-1] if bits[1] else bits[2]        # bez kotvy může za otiskem být pořadí


def rich(text: str) -> str:
    """Upravené znění → bezpečné HTML (nový řádek zůstane)."""
    return escape(text, quote=False).replace("\n", "<br>")


def _dressed(original: str, text: str) -> str:
    """Nové znění; tučný začátek věty zůstane tučný, když ho nové znění má."""
    lead = re.match(r"\s*<(strong|em|b)\b[^>]*>(.*?)</\1>", original, re.S)
    head = plain(lead.group(2)) if lead else ""
    if head and text.startswith(head):
        return f"<{lead.group(1)}>{rich(head)}</{lead.group(1)}>{rich(text[len(head):])}"
    return rich(text)


# --- strom prvků ------------------------------------------------------------------------------

@dataclass
class Node:
    tag: str
    attrs: dict
    start: int
    open_end: int
    close: int = -1
    end: int = -1
    children: list = field(default_factory=list)

    @property
    def css(self) -> set:
        return set((self.attrs.get("class") or "").split())


class _Tree(HTMLParser):
    """Strom prvků s přesným místem v textu – měnit se bude původní HTML, ne přepis."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=False)
        self.html = html
        self.lines = [0]
        for match in re.finditer("\n", html):
            self.lines.append(match.end())
        self.root = Node("", {}, 0, 0, len(html), len(html))
        self.stack = [self.root]
        # kresby se nečtou (jsou velké a text v nich se neupravuje); délka zůstane
        self.feed(SVG.sub(lambda m: "<svg>" + " " * (len(m[0]) - 11) + "</svg>", html))
        self.close()
        for node in self.stack[1:]:
            node.close = node.end = len(html)

    def _here(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        start = self._here()
        node = Node(tag, dict(attrs), start, start + len(self.get_starttag_text()))
        self.stack[-1].children.append(node)
        if tag in VOID:
            node.close = node.end = node.open_end
        else:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            node = self.stack.pop()
            node.close = node.end = node.open_end

    def handle_endtag(self, tag):
        here = self._here()
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag != tag:
                continue
            for node in self.stack[depth + 1:]:            # neuzavřené uvnitř
                node.close = node.end = here
            node = self.stack[depth]
            node.close, node.end = here, self.html.index(">", here) + 1
            del self.stack[depth:]
            return

    def handle_comment(self, data):
        start = self._here()
        end = start + len(data) + 7
        self.stack[-1].children.append(Node("#", {"text": data}, start, end, end, end))


# --- průchod zprávou ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Place:
    """Kde ve zprávě jsme: část, čeho se text týká a jestli je to řádek naměřených hodnot."""

    part: str = ""                # id části ve skladbě
    block: str = ""               # druh části (co_s_tim, vysledky…)
    anchor: str = ""
    metric: str = ""
    run: str = ""


@dataclass
class Outcome:
    html: str
    used: set = field(default_factory=set)        # klíče úprav, které se uplatnily
    texts: list = field(default_factory=list)     # (klíč, část, původní znění, upravené)


class _Pass:
    def __init__(self, html, *, sentences, elements, titles, editing, multiple, hidden, leftovers,
                 names, labels):
        self.html, self.editing = html, editing
        self.sentences, self.elements, self.titles = sentences, elements, titles
        self.multiple, self.hidden, self.leftovers = multiple, hidden, leftovers
        self.names, self.labels = names, labels
        self.ops: list[tuple[int, int, str]] = []
        self.count: dict = {}
        self.titled: set = set()
        self.used: set = set()
        self.texts: list = []
        self.removed: list[Node] = []

    def run(self) -> Outcome:
        tree = _Tree(self.html).root
        self._walk(tree, Place())
        if not self.editing:
            self._tidy(tree)
        return Outcome(self._assemble(), self.used, self.texts)

    # úseky se nepřekrývají: větší (celý prvek) má přednost před tím, co je uvnitř
    def _assemble(self) -> str:
        out, position = [], 0
        for start, end, text in sorted(self.ops, key=lambda op: (op[0], -op[1])):
            if start < position:
                continue
            out.append(self.html[position:start])
            out.append(text)
            position = end
        out.append(self.html[position:])
        return "".join(out)

    def _insert(self, at: int, text: str) -> None:
        self.ops.append((at, at, text))

    def _splits(self, node: Node) -> bool:
        """Prvek uvnitř řádku, který má vlastní text (důvod u doporučení, označený text)."""
        if node.tag not in INLINE or "data-u" in node.attrs or OWN_TEXT & node.css:
            return True
        return any(self._splits(child) for child in node.children if child.tag != "svg")

    def _walk(self, parent: Node, place: Place) -> None:
        position, here = parent.open_end, place
        cells = [c for c in parent.children if c.tag in ("td", "th")]
        for child in parent.children:
            if child.tag != "#" and child.tag != "svg" and not self._splits(child):
                continue                                     # součást souvislého textu
            if child.tag == "svg" and parent.tag not in ("figure", "div", "section", ""):
                continue                                     # značka v řádku (legenda)
            self._run(position, child.start, parent, here)
            position = child.end
            if child.tag == "#":
                here = self._marker(child, place, here)
            else:
                self._element(child, here, first=child is cells[0] if cells else True)
        self._run(position, parent.close, parent, here)

    def _marker(self, node: Node, outer: Place, here: Place) -> Place:
        text = node.attrs["text"]
        if match := OPENING.match(text):
            return Place(part=match.group(1), block=match.group(2))
        if text.startswith("/cast") and here.part and self.editing:
            self._insert(node.end, self._after(here))
        return outer

    def _after(self, place: Place) -> str:
        """Za částí: skryté části a výsledky, které sem patří, a místo k přidání."""
        last = place.block == "dolozka"               # kam nic nepatřilo, ukáže se na konci
        out = [_hidden(kind, key, name) for kind, key, name, blocks in self.leftovers
               if last or place.block in blocks]
        self.leftovers = [x for x in self.leftovers if not (last or place.block in x[3])]
        if place.part in self.labels and place.part not in self.titled:
            # část bez nadpisu (QR kód): posunout a skrýt ji jde kliknutím na její název
            out.insert(0, f'<button type="button" class="u-cast" data-u="cast" data-klic="'
                          f'{escape(place.part)}">{escape(self.labels[place.part])}</button>')
        out += [_hidden("cast", part, f"část {name}") for part, name, after in self.hidden
                if after == place.part]
        if not last:
            out.append(f'<div class="u-pridat"><button type="button" data-pridat="'
                       f'{escape(place.part)}">+ přidat sem text nebo graf</button></div>')
        return "".join(out)

    def _element(self, node: Node, place: Place, *, first: bool = True) -> None:
        attrs = node.attrs
        if node.tag in SKIP or "data-bez-uprav" in attrs:
            return
        if "data-prvek" in attrs and place.block:
            key = f"{self._scope(place)}|{attrs['data-prvek']}"
            if key in self.elements:
                self.used.add((ELEMENT, key))
                name = self.elements[key].get("nazev") or attrs.get("data-nazev", "")
                self.ops.append((node.start, node.end,
                                 _hidden(ELEMENT, key, name) if self.editing else ""))
                return
            if self.editing:
                self._insert(node.open_end - 1, f' data-klic-prvku="{escape(key)}"')
        if "data-u" in attrs:
            return                                           # upravuje se u zdroje
        if "data-kotva" in attrs:
            place = replace(place, anchor=attrs["data-kotva"])
        if "data-cislo" in attrs:
            place = replace(place, metric=attrs["data-cislo"], run=attrs.get("data-beh", ""))
        if node.tag == "td" and place.block not in FIXED:
            # řádek s výsledkem: název je text, ostatní buňky čísla; jinde je číslo dopočítané
            number = place.metric and (not first or place.metric == CLIENT)
            if number or {"cislo", "posouzeni"} & node.css:
                if self.editing:
                    self._insert(node.open_end - 1, (
                        f' data-u="cislo" data-klic="{escape(place.metric)}" '
                        f'data-beh="{escape(place.run)}"') if place.metric
                        else ' data-u="vypocet"')
                return
        if (node.tag == "h2" or "data-nadpis" in attrs) and place.part not in ("", *self.titled):
            self.titled.add(place.part)
            self._title(node, place)
            return
        self._walk(node, place)

    def _scope(self, place: Place) -> str:
        return place.block + (f"#{place.part}" if place.block in self.multiple else "")

    def _title(self, node: Node, place: Place) -> None:
        """Nadpis části: číslo kapitoly zůstane, název jde změnit."""
        inner = self.html[node.open_end:node.close]
        number = re.match(r"\s*\d+\.\s+", inner)
        start = node.open_end + (number.end() if number else 0)
        name = plain(self.html[start:node.close])
        title = self.titles.get(place.part, "")
        if title:
            self.used.add(("cast", place.part))
        if self.editing:
            self._insert(node.open_end - 1, f' data-u="cast" data-klic="{escape(place.part)}"'
                         + (f' data-puvodni="{escape(name)}" data-upraveno' if title else ""))
        if title:
            self.ops.append((start, node.close, rich(title)))

    def _run(self, start: int, end: int, parent: Node, place: Place) -> None:
        if not place.block or end <= start:
            return
        raw = self.html[start:end]
        start += len(raw) - len(raw.lstrip())
        end -= len(raw) - len(raw.rstrip())
        raw = raw.strip()
        if not raw or "<svg" in raw:
            return
        text = plain(raw)
        if not re.search(r"\w", text):
            return
        kind = FIXED.get(place.block)
        if kind == "karta" and parent.tag == "h1":
            kind = None                                      # název zprávy přepsat jde
        if kind:
            if self.editing:
                self._wrap(start, end, raw, kind, place.block)
            return
        # text, který je na obrazovce a v tisku napsaný jinak, má otisk daný šablonou
        mark = parent.attrs.get("data-otisk") or digest(self._without_names(text))
        key = f"{self._scope(place)}|{place.anchor}|{mark}"
        if not place.anchor:       # stejný text podruhé (u kotvy jde o totéž: karta i tabulka)
            self.count[key] = n = self.count.get(key, -1) + 1
            key = f"{key}|{n}" if n else key
        entry = self.sentences.get(key)
        self.texts.append((key, place.part, text, entry))
        # u názvu výsledku nabídne okénko schovat celý výsledek, ne jen jeho název
        result = place.metric if place.metric not in NOT_RESULT and (
            parent.tag in ("td", "h3") or "zz-karta-nazev" in parent.css) else ""
        if entry is None:
            if self.editing:
                self._wrap(start, end, raw, SENTENCE, key, result=result)
            return
        self.used.add((SENTENCE, key))
        if entry["akce"] == "skryt":
            self.removed.append(parent)
            self.ops.append((start, end, _hidden(SENTENCE, key, text) if self.editing else ""))
            return
        new = _dressed(raw, self._with_names(entry["text"]))
        if self.editing:
            self._wrap(start, end, new, SENTENCE, key, original=text, only=entry.get("jen", ""),
                       result=result)
        else:
            self.ops.append((start, end, new))

    def _wrap(self, start, end, inner, kind, key, *, original="", only="", result="") -> None:
        extra = (f' data-puvodni="{escape(original)}" data-upraveno' if original else "") + (
            f' data-jen="{escape(only)}"' if only else "") + (
            f' data-vysledek="{escape(result)}"' if result else "")
        self.ops.append((start, end, f'<span data-u="{kind}" data-klic="{escape(key)}"{extra}>'
                                     f"{inner}</span>"))

    # jména klientů (týmová zpráva): do úpravy se ukládají kódy, ukazují se jména podle čtenáře
    def _without_names(self, text: str) -> str:
        return names_to_codes(text, self.names)

    def _with_names(self, text: str) -> str:
        return codes_to_names(text, self.names)

    def _tidy(self, root: Node) -> None:
        """Po skrytém textu nezůstane prázdný odstavec ani odrážka."""
        gone = [(s, e) for s, e, text in self.ops if not text]
        parents = {id(node): node for node in self.removed}
        for node in parents.values():
            if node.tag in ("p", "li", "h3", "h4", "figcaption", "dd", "div") and self._empty(
                    node, gone):
                self.ops.append((node.start, node.end, ""))
                gone.append((node.start, node.end))
        self._lists(root, gone)

    def _lists(self, node: Node, gone) -> None:
        for child in node.children:
            if child.tag in ("ul", "ol") and any(s >= child.start and e <= child.end
                                                 for s, e in gone):
                if self._empty(child, gone):
                    self.ops.append((child.start, child.end, ""))
            elif child.children:
                self._lists(child, gone)

    def _empty(self, node: Node, gone) -> bool:
        inner, position = [], node.open_end
        for start, end in sorted(gone):
            if start >= position and end <= node.close:
                inner.append(self.html[position:start])
                position = end
        inner.append(self.html[position:node.close])
        rest = "".join(inner)
        return "<svg" not in rest and "<table" not in rest and not re.search(r"\w", plain(rest))


def _hidden(kind: str, key: str, name: str) -> str:
    name = " ".join((name or "").split())
    if len(name) > 90:
        name = name[:88].rstrip() + "…"
    return (f'<span class="u-skryto" data-druh="{kind}" data-klic="{escape(key)}">'
            f'Nezobrazí se: {escape(name)} <button type="button" data-vratit>Vrátit</button></span>')


def names_to_codes(text: str, names: dict) -> str:
    """Jména klientů → kódy (delší jméno dřív, ať „Jana Nová“ nepřebije „Jana Nováková“)."""
    for code, name in sorted((names or {}).items(), key=lambda x: -len(x[1] or "")):
        if name and name != code:
            text = text.replace(name, f"[[{code}]]")
        text = re.sub(rf"(?<!\[\[){re.escape(code)}(?!\]\])", f"[[{code}]]", text)
    return text


# Kód klienta v textu: [[FTVS-0001]]. Má písmeno i číslici – dat grafů ([[1, 2]], [[null]])
# ani dvojitých závorek, které napsal člověk, se náhrada netýká.
_CODE = re.compile(r"\[\[([^\W\d][\w-]*\d[\w-]*)\]\]")


def codes_to_names(text: str, names: dict | None) -> str:
    """Kódy → jména, jak je vidí čtenář; koho nevidí nebo ve zprávě už není, zůstane kódem."""
    return _CODE.sub(lambda m: (names or {}).get(m[1]) or m[1], text)


def codes_in_html(html: str, names: dict) -> str:
    """Totéž ve vykreslené zprávě (jméno se vkládá jako text, ne jako HTML)."""
    return _CODE.sub(lambda m: escape(names.get(m[1]) or m[1]), html)


# --- hotová zpráva a zpráva k úpravám --------------------------------------------------------------

def finish(html: str, *, sentences=None, elements=None, titles=None, editing: bool = False,
           multiple=(), hidden=(), leftovers=(), names=None, labels=None) -> Outcome:
    """
    Propíše úpravy do vykreslené zprávy. ``sentences`` a ``elements`` = úpravy podle klíče,
    ``titles`` = vlastní nadpisy částí {id: nadpis}, ``multiple`` = části, které ve zprávě smí
    být víckrát, ``names`` = jména klientů podle kódu (týmová zpráva). K úpravám navíc
    ``hidden`` = skryté části [(id, název, za kterou částí)], ``leftovers`` = skryté výsledky
    a nálezy [(druh, klíč, název, části, kam patří)] a ``labels`` = názvy částí {id: název}.
    """
    outcome = Outcome(html)
    if editing or sentences or elements or titles:
        outcome = _Pass(html, sentences=sentences or {}, elements=elements or {},
                        titles=titles or {}, editing=editing, multiple=set(multiple),
                        hidden=list(hidden), leftovers=list(leftovers), names=names or {},
                        labels=labels or {}).run()
    if not editing:
        outcome.html = COMMENTS.sub("", MARKS.sub("", outcome.html))
    return outcome
