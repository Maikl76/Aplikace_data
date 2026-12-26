"""
Úpravy přímo ve zprávě (docs/zpravy.md, „Kliknutím změníte, křížkem vyřadíte“).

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
- **k úpravám** (náhled na stránce zprávy): texty dostanou značku, na kterou se kliká, u částí,
  výsledků, testů, grafů a řádků tabulek je křížek, co se vyřadí, se ukáže jako tenký řádek
  s tlačítkem Vrátit a mezi částmi je místo k přidání.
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
# co křížek vyřadí z celé zprávy, ne jen z místa, kde je (apps.reports.adjust)
RESULT, TEST = "ukazatel", "test"

MARKS = re.compile(r' data-(?:u|klic|beh|kotva|prvek|nazev|cislo|varianta|test|ukazatel|upraveno'
                   r'|bez-uprav|jen|nadpis|otisk)(?![\w-])(?:="[^"]*")?')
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
    head: bool = False            # záhlaví tabulky
    merged: bool = False          # tabulka se sloučenými řádky: jeden z ní vyjmout nejde


@dataclass
class Outcome:
    html: str
    used: set = field(default_factory=set)        # klíče úprav, které se uplatnily
    texts: list = field(default_factory=list)     # (klíč, část, původní znění, upravené)


class _Pass:
    def __init__(self, html, *, sentences, elements, titles, editing, multiple, hidden, leftovers,
                 names, labels, results, removable):
        self.html, self.editing = html, editing
        self.results, self.removable = results, removable
        self.names_piece: set[int] = set()          # text je název toho, co křížek vedle vyřadí
        self.columns: dict[int, str] = {}           # záhlaví sloupce → klíč k vyřazení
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

    # úseky se nepřekrývají: větší (celý prvek) má přednost před tím, co je uvnitř; co se na
    # stejném místě jen vkládá, přijde před ním
    def _assemble(self) -> str:
        out, position = [], 0
        for start, end, text in sorted(self.ops, key=lambda op: (op[0], op[1] > op[0], -op[1])):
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
        """Za částí: vyřazené části a výsledky, které sem patří, a místo k přidání."""
        last = place.block == "dolozka"               # kam nic nepatřilo, ukáže se na konci
        out = [_hidden(kind, key, name) for kind, key, name, blocks in self.leftovers
               if last or place.block in blocks]
        self.leftovers = [x for x in self.leftovers if not (last or place.block in x[3])]
        if place.part in self.labels and place.part not in self.titled:
            # část bez nadpisu (QR kód): posunout a vyřadit ji jde u jejího názvu
            name = self.labels[place.part]
            cross = _cross("cast", place.part, name) if place.part in self.removable else ""
            out.insert(0, f'<div class="u-cast-radek"><button type="button" class="u-cast" '
                          f'data-u="cast" data-klic="{escape(place.part)}">{escape(name)}</button>'
                          f'{cross}</div>')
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
        if self.editing or self.elements:                # jinde není co vyřadit ani vracet
            if node.tag == "thead":
                place = replace(place, head=True)
            elif node.tag == "table" and place.block:
                place = replace(place, head=False, merged=any(
                    "rowspan" in cell.attrs for row in _rows(node) for cell in _cells(row)))
                if self._table(node, place):
                    return
            if (piece := self._piece(node, place)) and self._remove(node, *piece):
                return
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

    # --- co jde ze zprávy vyřadit celé ---------------------------------------------------------

    def _piece(self, node: Node, place: Place) -> tuple[str, str, str] | None:
        """
        Co vyřadí křížek u tohoto prvku: (druh, klíč, název). Výsledek, test a klient zmizí
        z celé zprávy, řádek jiné tabulky, graf a rozklikávací část jen odsud.
        """
        attrs, metric = node.attrs, node.attrs.get("data-cislo", "")
        if not place.block:
            return None
        if "data-prvek" in attrs:
            return ELEMENT, f"{self._scope(place)}|{attrs['data-prvek']}", attrs.get(
                "data-nazev", "")
        row = node.tag == "tr"
        if place.block in FIXED or not (row or metric or {"data-test", "data-ukazatel"} & set(attrs)):
            return None
        if row and (place.head or place.merged or not self._named(node)):
            return None
        name = self._name(node)
        if "data-test" in attrs:
            return TEST, attrs["data-test"], name.split(" · ")[0]
        if "data-ukazatel" in attrs:
            return RESULT, attrs["data-ukazatel"], name
        if place.block in self.results and metric == CLIENT:
            return CLIENT, attrs.get("data-kotva", ""), name
        if place.block in self.results and metric not in NOT_RESULT:
            which = attrs.get("data-varianta", "")
            return RESULT, f"{metric}|{which}" if which else metric, name
        what = attrs.get("data-kotva") or digest(self._without_names(name))
        return ELEMENT, f"{self._scope(place)}|{'radek' if row else 'karta'}|{what}", name

    def _named(self, node: Node) -> Node | None:
        """Kde má prvek svůj název: první buňka řádku, nadpis karty, jinak on sám."""
        if node.tag == "tr":
            cells = _cells(node)
            return cells[0] if cells and re.search(r"\w", self._text(cells[0])) else None
        if "data-cislo" in node.attrs:
            return next((c for c in node.children if c.tag != "#" and self._text(c)), node)
        return node

    def _text(self, node: Node) -> str:
        return " ".join(plain(self.html[node.open_end:node.close]).split())

    def _name(self, node: Node) -> str:
        return self._text(self._named(node) or node)

    def _remove(self, node: Node, kind: str, key: str, name: str) -> bool:
        """Vyřazený prvek (jen odsud) nahradí řádek s Vrátit, u ostatních přibude křížek."""
        if kind == ELEMENT and key in self.elements:
            self.used.add((ELEMENT, key))
            gone = _hidden(ELEMENT, key, self.elements[key].get("nazev") or name)
            if node.tag == "tr":
                width = sum(_span(c) for c in _cells(node)) or 1
                gone = f'<tr class="u-skryto-radek"><td colspan="{width}">{gone}</td></tr>'
            self.ops.append((node.start, node.end, gone if self.editing else ""))
            return True
        if not self.editing:
            return False
        named = self._named(node) or node
        self.names_piece.add(id(named))
        if node.tag == "details":                      # křížek do řádku, na který se kliká
            named = next((c for c in node.children if c.tag == "summary"), node)
        corner = node.tag not in ("tr", "th", "details") and kind in (ELEMENT, RESULT)
        if corner:                                     # karta, graf: křížek do rohu
            named = node
            graph = node.tag == "figure" or "graf" in node.css
            self._insert(node.open_end - 1, " data-kus" + (
                f' data-klic-prvku="{escape(key)}"' if graph else ""))
        self._insert(named.open_end, _cross(kind, key, name, corner=corner))
        return False

    def _table(self, table: Node, place: Place) -> bool:
        """Vyřazené sloupce; tabulka, ze které někdo vyřadil všechny řádky, nezůstane prázdná."""
        head = next((row for row in _rows(table) if any(c.tag == "th" for c in _cells(row))
                     and all(c.tag == "th" for c in _cells(row))), None)
        body = [row for row in _rows(table) if row is not head]
        if place.block in FIXED or place.merged:
            return False
        if not self.editing and self.elements and body:
            pieces = [self._piece(row, place) for row in body]
            if all(p and p[0] == ELEMENT and p[1] in self.elements for p in pieces):
                self.used |= {(ELEMENT, p[1]) for p in pieces}
                self.ops.append((table.start, table.end, ""))
                return True
        cells = _cells(head) if head else []
        if any(_span(cell) > 1 for cell in cells):
            return False
        for index, cell in enumerate(cells[1:], start=1):
            text = self._text(cell)
            if "data-ukazatel" in cell.attrs or not re.search(r"\w", text):
                continue
            key = f"{self._scope(place)}|sloupec|{digest(text)}"
            if key not in self.elements:
                self.columns[id(cell)] = key
                continue
            self.used.add((ELEMENT, key))
            for row in _rows(table):
                self._drop_cell(row, index)
            if self.editing:
                self._insert(table.end, _hidden(ELEMENT, key, self.elements[key].get("nazev")
                                                or text))
        return False

    def _drop_cell(self, row: Node, index: int) -> None:
        """Vyjme z řádku jeden sloupec; buňka přes víc sloupců se o něj jen zúží."""
        position = 0
        for cell in _cells(row):
            width = _span(cell)
            if position <= index < position + width:
                if width == 1:
                    self.ops.append((cell.start, cell.end, ""))
                else:
                    tag = self.html[cell.start:cell.open_end]
                    self.ops.append((cell.start, cell.open_end, re.sub(
                        r'colspan="\d+"', f'colspan="{width - 1}"', tag)))
                return
            position += width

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
            if place.part in self.removable:
                self._insert(node.open_end, _cross("cast", place.part, title or name, word=True))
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
        # u názvu výsledku, testu nebo řádku nabídne okénko vyřadit to celé, u záhlaví sloupec
        whole = id(parent) in self.names_piece
        column = self.columns.get(id(parent), "")
        if entry is None:
            if self.editing:
                self._wrap(start, end, raw, SENTENCE, key, whole=whole, column=column)
            return
        self.used.add((SENTENCE, key))
        if entry["akce"] == "skryt":
            self.removed.append(parent)
            self.ops.append((start, end, _hidden(SENTENCE, key, text) if self.editing else ""))
            return
        new = _dressed(raw, self._with_names(entry["text"]))
        if self.editing:
            self._wrap(start, end, new, SENTENCE, key, original=text, only=entry.get("jen", ""),
                       whole=whole, column=column)
        else:
            self.ops.append((start, end, new))

    def _wrap(self, start, end, inner, kind, key, *, original="", only="", whole=False,
              column="") -> None:
        extra = (f' data-puvodni="{escape(original)}" data-upraveno' if original else "") + (
            f' data-jen="{escape(only)}"' if only else "") + (" data-cele" if whole else "") + (
            f' data-sloupec="{escape(column)}"' if column else "")
        self.ops.append((start, end, f'<span data-u="{kind}" data-klic="{escape(key)}"{extra}>'
                                     f"{inner}</span>"))

    # jména klientů (týmová zpráva): do úpravy se ukládají kódy, ukazují se jména podle čtenáře
    def _without_names(self, text: str) -> str:
        return names_to_codes(text, self.names)

    def _with_names(self, text: str) -> str:
        return codes_to_names(text, self.names)

    def _tidy(self, root: Node) -> None:
        """Po vyřazeném textu nezůstane prázdný odstavec ani odrážka."""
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


def _rows(table: Node) -> list[Node]:
    """Řádky tabulky (i v záhlaví a těle), bez tabulek uvnitř buněk."""
    out = []
    for child in table.children:
        if child.tag == "tr":
            out.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            out += [row for row in child.children if row.tag == "tr"]
    return out


def _cells(row: Node) -> list[Node]:
    return [c for c in row.children if c.tag in ("td", "th")]


def _span(cell: Node) -> int:
    text = cell.attrs.get("colspan") or "1"
    return int(text) if text.isdigit() else 1


def _short(name: str, limit: int = 90) -> str:
    name = " ".join((name or "").split())
    return name if len(name) <= limit else name[:limit - 2].rstrip() + "…"


def _hidden(kind: str, key: str, name: str) -> str:
    """Řádek místo toho, co někdo vyřadil – jen v náhledu k úpravám."""
    return (f'<span class="u-skryto" data-druh="{kind}" data-klic="{escape(key)}">'
            f'Vyřazeno: {escape(_short(name))} '
            f'<button type="button" data-vratit>Vrátit</button></span>')


def _cross(kind: str, key: str, name: str, *, word: bool = False, corner: bool = False) -> str:
    """Křížek u části, výsledku, testu, grafu nebo řádku: vyřadí je ze zprávy."""
    name = _short(name)
    label = escape(f"Vyřadit ze zprávy: {name}")
    return (f'<button type="button" class="u-x{" u-x-roh" if corner else ""}" '
            f'data-vyradit="{kind}" data-klic="{escape(key)}" data-nazev="{escape(name)}" '
            f'title="{label}" aria-label="{label}">'
            f'{"<span>vyřadit</span> " if word else ""}×</button>')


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
           multiple=(), hidden=(), leftovers=(), names=None, labels=None, results=(),
           removable=()) -> Outcome:
    """
    Propíše úpravy do vykreslené zprávy. ``sentences`` a ``elements`` = úpravy podle klíče,
    ``titles`` = vlastní nadpisy částí {id: nadpis}, ``multiple`` = části, které ve zprávě smí
    být víckrát, ``names`` = jména klientů podle kódu (týmová zpráva), ``results`` = části,
    kde řádek je výsledek (vyřadí se z celé zprávy). K úpravám navíc ``hidden`` = vyřazené
    části [(id, název, za kterou částí)], ``leftovers`` = vyřazené výsledky a nálezy
    [(druh, klíč, název, části, kam patří)], ``labels`` = názvy částí {id: název}
    a ``removable`` = id částí, které vyřadit jde.
    """
    outcome = Outcome(html)
    if editing or sentences or elements or titles:
        outcome = _Pass(html, sentences=sentences or {}, elements=elements or {},
                        titles=titles or {}, editing=editing, multiple=set(multiple),
                        hidden=list(hidden), leftovers=list(leftovers), names=names or {},
                        labels=labels or {}, results=set(results),
                        removable=set(removable)).run()
    if not editing:
        outcome.html = COMMENTS.sub("", MARKS.sub("", outcome.html))
    return outcome
