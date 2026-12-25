"""
Asistentka – nápověda jako podklad pro odpovědi.

Zdroje: dokumenty ``docs/*.md``, stránka O aplikaci a návod ke genetice (kapitoly se
snímky). Každý zdroj se rozdělí na **pasáže** po nadpisech; části „Pro programátora“
a vnitřní dokumenty se vynechají. Hledá se bez diakritiky a s hrubým českým kmenem
(zpráva / zprávy / zprávu → zprav), řadí se podle shody slov s nadpisem i textem.

Nic se neposílá ven: index je v paměti aplikace a vzniká z jejích vlastních souborů.
O klientech v něm nic není – jen popis toho, jak aplikace funguje.
"""

from __future__ import annotations

import html
import json
import logging
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

DOCS = Path(settings.BASE_DIR) / "docs"
ABOUT = Path(settings.BASE_DIR) / "templates" / "core" / "about.html"
GUIDE = Path(settings.BASE_DIR) / "apps" / "genetics" / "navod"
# vnitřní dokument (soulad s podklady) uživateli s aplikací neporadí
SKIP_DOCS = {"genetika-soulad-s-podklady.md"}
# dokumenty vypínatelných částí (Co aplikace ukazuje) – vypnuté asistentka nečte
DOC_MODULES = {"baterie.md": "sporty", "hodnoceni-sportu.md": "hodnoceni",
               "mdc-a-swc.md": "mdc", "naroky-sportu.md": "naroky"}
SKIP_HEADINGS = ("pro programátora", "jak přidat kroky do nové části")
MAX_CHARS = 1600            # delší pasáž se rozdělí po odstavcích
# kapitoly stránky O aplikaci, které se nedělí po odrážkách (přehled dlaždic „Co aplikace umí“)
WHOLE_CHAPTERS = {"umi"}
FAQ = "faq"                 # kapitola Časté otázky: každá otázka je vlastní malý celek


@dataclass(frozen=True)
class Passage:
    key: str                # „pravidla.md#souvislosti-mezi-metodikami“
    doc: str                # soubor / „o-aplikaci“ / „genetika-navod“
    source: str             # název dokumentu
    heading: str            # „Souvislosti mezi metodikami › Časové okno“
    text: str               # text pasáže (Markdown)
    url: str = ""           # kde to je v aplikaci (O aplikaci, návod)
    intro: bool = False     # první pasáž celku – říká, co téma je
    topic: str = ""         # kapitola stránky O aplikaci („role“, „import“…)
    whole: str = ""         # celek, o kterém pasáž je: dokument, kapitola O aplikaci, návodu
    keywords: str = ""      # další slova, kterými se na totéž lidé ptají (data-slova v šabloně)
    targets: tuple = ()     # stránky, kde se to dělá (data-cil v šabloně; klíče z targets.py)


# --- čtení zdrojů ----------------------------------------------------------------------

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize(text)).strip("-")


def _chunks(text: str) -> list[str]:
    """Dlouhou pasáž rozdělí po odstavcích; odstavec delší než limit po řádcích."""
    text = text.strip()
    if len(text) <= MAX_CHARS:
        return [text] if text else []
    blocks = []
    for block in re.split(r"\n\s*\n", text):
        if len(block) <= MAX_CHARS:
            blocks.append((block, "\n\n"))
            continue
        for line in block.splitlines():
            if len(line) <= MAX_CHARS:
                blocks.append((line, "\n"))
            else:                                   # jedna dlouhá odrážka: po větách
                blocks.extend((sentence, " ") for sentence in re.split(r"(?<=[.!?])\s+", line))
    out, current = [], ""
    for block, glue in blocks:
        if current and len(current) + len(block) > MAX_CHARS:
            out.append(current.strip())
            current = ""
        current += block + glue
    if current.strip():
        out.append(current.strip())
    return out


def _markdown(path: Path) -> list[Passage]:
    lines = path.read_text(encoding="utf-8").splitlines()
    title = next((line[2:].strip() for line in lines if line.startswith("# ")), path.stem)
    sections, h2, h3, body, code = [], "", "", [], False

    def flush():
        heading = " › ".join(x for x in (h2, h3) if x) or title
        sections.append((heading, "\n".join(body)))

    for line in lines:
        if line.startswith("```"):
            code = not code
        if not code and line.startswith("## "):
            flush()
            h2, h3, body = line[3:].strip(), "", []
        elif not code and line.startswith("### "):
            flush()
            h3, body = line[4:].strip(), []
        elif not (line.startswith("# ") and not code):
            body.append(line)
    flush()
    out = []
    for heading, text in sections:
        if any(heading.lower().startswith(skip) for skip in SKIP_HEADINGS):
            continue
        for i, chunk in enumerate(_chunks(text)):
            out.append(Passage(key=f"{path.name}#{_slug(heading)}" + (f"-{i + 1}" if i else ""),
                               doc=path.name, source=title, heading=heading, text=chunk,
                               intro=not out, whole=title))
    return out


TAG = re.compile(r"<[^>]+>")
TEMPLATE = re.compile(r"\{%.*?%\}|\{#.*?#\}|\{\{.*?\}\}", re.S)
BLOCK_END = re.compile(r"</(?:p|div|ul|ol|dl|table|section|details|h3|h4)>", re.I)
MARKS = (("strong", "**"), ("b", "**"), ("em", "*"), ("code", "`"))


def _text(fragment: str) -> str:
    """Kousek HTML (nadpis) → jeden řádek textu."""
    return " ".join(html.unescape(TAG.sub("", TEMPLATE.sub("", fragment))).split())


def _plain(fragment: str) -> str:
    """
    HTML kapitoly O aplikaci → text ve stylu Markdownu: odstavce, odrážky, řádky tabulek
    (``| a | b |``), pojmy tučně. Konce řádků ve zdroji nic neznamenají, jako v prohlížeči.
    """
    fragment = " ".join(TEMPLATE.sub("", fragment).split())
    fragment = re.sub(r"<svg\b.*?</svg>", "", fragment)
    fragment = re.sub(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>", r"\n- <strong>\1:</strong> ", fragment)
    fragment = re.sub(r"<a\b[^>]*napoveda-dlazdice[^>]*>|<li[^>]*>", "\n- ", fragment)
    fragment = re.sub(r"<strong>([^<]*)</strong>\s*<br\s*/?>", r"<strong>\1:</strong> ", fragment)
    fragment = re.sub(r"<tr[^>]*>", "\n| ", fragment)
    fragment = re.sub(r"</t[dh]>", " | ", fragment)
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    fragment = BLOCK_END.sub("\n\n", fragment)
    for tag, mark in MARKS:
        fragment = re.sub(rf"<{tag}\b[^>]*>\s*(.*?)\s*</{tag}>",
                          lambda m, mark=mark: f"{mark}{m.group(1)}{mark}" if m.group(1) else "",
                          fragment)
    text = html.unescape(TAG.sub("", fragment))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


LABEL = re.compile(r"^- \*\*([^*\n]{2,70}?)\*\*")
MIN_ITEM = 110              # kratší odrážka zůstane v úvodu kapitoly (dlaždice, výčty)


def _labelled(text: str) -> tuple[str, list[tuple[str, str]]]:
    """
    Text kapitoly → (zbytek, [(návěští, odrážka), …]). Odrážka, která začíná tučným návěštím
    („- **Smazat koncept:** …“) a něco vysvětluje, je sama malé téma: dostane vlastní pasáž
    s návěštím v nadpisu, aby ji hledání našlo přesně. Odstavce, tabulky a krátké nebo
    nepojmenované odrážky zůstanou pohromadě jako úvod kapitoly.
    """
    groups: list[tuple[str | None, list[str]]] = []
    for line in text.splitlines():
        match = LABEL.match(line)
        if match:
            groups.append((match.group(1).strip(" :"), [line]))
        elif (groups and groups[-1][0] is not None and line.strip()
              and not line.startswith(("- ", "|"))):
            groups[-1][1].append(line)              # pokračování odrážky na dalším řádku
        else:
            if not groups or groups[-1][0] is not None:
                groups.append((None, []))
            groups[-1][1].append(line)
    rest, items = [], []
    for label, lines in groups:
        body = "\n".join(lines)
        if label is not None and len(body) >= MIN_ITEM:
            items.append((label, body))
        else:
            rest.append(body)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(rest)).strip(), items


def _about_state() -> dict:
    """
    Stav, podle kterého stránka O aplikaci volí větu: běží jazykový model a kde, a které
    části pracoviště ukazuje (vypnuté kapitoly asistentka nečte). Oprávnění se nepředávají –
    pasáž pak říká „vidí jen správce“, což platí pro každého tazatele.
    """
    from apps.core import modules
    from apps.reports import llm

    return {"moduly": {m.key: modules.enabled(m.key) for m in modules.MODULES},
            "llm_enabled": llm.is_enabled(), "llm_model": getattr(settings, "LLM_MODEL", ""),
            "llm_info": {"enabled": llm.is_enabled(), "remote": llm.is_remote(),
                         "host": llm.host_of(), "blocked": llm.blocked_reason()}}


def _about_html() -> str:
    """
    Obsah stránky O aplikaci vykreslený šablonami: z vět „buď – anebo“ zůstane ta, která
    teď platí. Kdyby šablonu nešlo vykreslit samostatně, značky se jen odstraní.
    """
    from django.template import engines

    source = ABOUT.read_text(encoding="utf-8")
    flat = re.sub(r"\{%\s*(?:extends|block|endblock)\b.*?%\}", "", source)
    try:
        return engines["django"].from_string(flat).render(_about_state())
    except Exception:
        logger.exception("Stránku O aplikaci nešlo pro asistentku vykreslit; čte se bez podmínek")
        return TEMPLATE.sub("", source)


def _about_chapter(anchor: str, body: str, base: str) -> list[Passage]:
    """Jedna kapitola stránky O aplikaci → pasáže: úvod, podkapitoly, pojmenované odrážky."""
    # častá otázka je sama malá kapitola: otázka = nadpis, odpověď = text; atribut
    # data-slova nese další slova, kterými se na totéž lidé ptají
    body = re.sub(r"<details([^>]*)>\s*<summary[^>]*>(.*?)</summary>", r"<h3\1>\2</h3>", body,
                  flags=re.S)
    h2 = re.search(r"<h2[^>]*>(.*?)</h2>", body, re.S)
    chapter = _text(h2.group(1)) if h2 else anchor
    parts = re.split(r"<h3([^>]*)>(.*?)</h3>", body[h2.end():] if h2 else body, flags=re.S)
    blocks = [("", "", parts[0])] + list(zip(parts[1::3], parts[2::3], parts[3::3], strict=False))
    out: list[Passage] = []
    used: dict[str, int] = {}

    def add(heading: str, text: str, slug: str, keywords: str = "", question: str = "",
            goals: tuple = ()) -> None:
        for chunk in _chunks(text):
            used[slug] = used.get(slug, 0) + 1
            # častá otázka je sama malý celek o své otázce (ne o „častých otázkách“)
            out.append(Passage(key=f"o-aplikaci#{anchor}-{slug}"
                                   + (f"-{used[slug]}" if used[slug] > 1 else ""),
                               doc="o-aplikaci", source="O aplikaci", heading=heading,
                               text=chunk, url=f"{base}#{anchor}", topic=anchor,
                               intro=bool(question) or not out,
                               whole=f"{question} {keywords}".strip() if question else chapter,
                               keywords=keywords, targets=goals))

    for attrs, sub, fragment in blocks:
        sub = _text(sub)
        words = re.search(r'data-slova="([^"]*)"', attrs)
        goals = re.search(r'data-cil="([^"]*)"', attrs)
        heading = " › ".join(x for x in (chapter, sub) if x)
        slug = _slug(sub)[:60] or "uvod"
        text = _plain(fragment)
        if anchor == FAQ and sub:
            add(heading, text, slug, html.unescape(words.group(1)) if words else "", question=sub,
                goals=tuple(goals.group(1).split()) if goals else ())
            continue
        rest, items = (text, []) if anchor in WHOLE_CHAPTERS else _labelled(text)
        add(heading, rest, slug)
        for label, item in items:
            # pojmenovaná odrážka je také malý celek o svém návěští
            add(f"{heading} › {label}", item, f"{slug}-{_slug(label)[:50]}", question=label)
    return out


def _about() -> list[Passage]:
    from django.urls import reverse

    if not ABOUT.exists():
        return []
    base = reverse("about")
    out = []
    for match in re.finditer(r'<section id="([a-z0-9-]+)"[^>]*data-kapitola[^>]*>(.*?)</section>',
                             _about_html(), re.S):
        out.extend(_about_chapter(match.group(1), match.group(2), base))
    return out


def _guide() -> list[Passage]:
    from django.urls import NoReverseMatch, reverse

    out = []
    for path in sorted(GUIDE.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            url = reverse("genetics_guide_chapter", args=[data["slug"]])
        except (ValueError, KeyError, NoReverseMatch):
            continue
        steps = "\n".join(f"{n}. {s.get('nazev', '')}: {' '.join(s.get('text', []))}"
                          for n, s in enumerate(data.get("kroky", []), start=1))
        text = "\n\n".join(x for x in (data.get("uvod", ""), steps) if x)
        name = data.get("nazev", data["slug"])
        for i, chunk in enumerate(_chunks(text)):
            out.append(Passage(key=f"genetika-navod#{data['slug']}" + (f"-{i + 1}" if i else ""),
                               doc="genetika-navod", source="Návod ke genetice", heading=name,
                               text=chunk, url=url, intro=i == 0, whole=name))
    return out


# --- hledání ---------------------------------------------------------------------------

WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset("""
a aby ale ani ano asi az bez by byl byla bylo byly byt co coz ci do ho i ja jak jake jaky
jako je jeho jej jeji jejich jen jeste ji jich jim jine jiz jsem jsi jsme jsou jste k kam
kde kdo kdyz ke ktera ktere kteri ktery ma mam mate me mezi mi mit mne mu muze muj my na nad
nam nas nebo nez nic o od on ona oni ono pak po pod podle pokud pri pro proc proto s se si
sve svuj ta tak take tam te ten tento teto to tohle toho tom tomu tu tuto ty u uz v vam vas
ve vice vsak z za ze zda
ahoj bude budeme budete budou budu ceho cemu cim dekuji diky dobry jaka jakou jakym kdy kolik
lze musi musim prosim tady tedy treba vcera zde zitra
jejim jejimu ji jim mne nej ni nim tim to toto tohoto ted uz
""".split())
# koncovky (bez diakritiky), nejdelší první – hrubý kmen, ne jazykověda
SUFFIXES = ("ovani", "ovych", "ovym", "ovat", "eni", "ani", "aji", "aju", "uje", "uju", "uji",
            "ami", "ach", "ech", "emi", "eho", "emu", "iho", "imu", "ich", "imi", "ych", "ymi",
            "ove", "ovi",
            "ou", "um", "em", "am", "at", "it", "et", "ym", "im", "mi",
            "a", "e", "i", "o", "u", "y")
VOWELS = "aeiouy"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


# Tvary, které hrubý kmen nespojí: nepravidelné skloňování (den – dne), sloveso a podstatné
# jméno od téhož (přenesu – přenos, vytisknu – tisk) a běžná synonyma. Kmen → společný kmen.
SAME = {
    "dne": "den", "dni": "den", "dnu": "den", "dny": "den", "dnum": "den", "dnech": "den",
    "prens": "prenos", "prenest": "prenos", "prenas": "prenos", "prenesen": "prenos",
    "vytiskn": "tisk", "vytisknout": "tisk", "vytisk": "tisk", "tiskn": "tisk",
    "tisknout": "tisk", "tiskov": "tisk",
    "zapomnl": "zapomen", "zapomenut": "zapomen", "zapomenout": "zapomen",
    "referencn": "referenc",
    "zadav": "zad", "uklad": "uloz", "namern": "mer",
    "odstran": "smaz", "vymaz": "smaz", "maz": "smaz", "smazan": "smaz",
    "zapnout": "zapn", "zapnut": "zapn", "vypnout": "vypn", "vypnut": "vypn",
    "mobil": "telefon",
    # ženské tvary a hovorová slova pro totéž
    "laborantk": "laborant", "kolegyn": "kolg", "trenerk": "trenr", "kouc": "trenr",
    # klient se dřív jmenoval sportovec a kolegové mu tak říkají dál
    "sportovc": "klient", "sportovkyn": "klient", "hrac": "klient", "hrack": "klient",
    "zavodnik": "klient", "klientk": "klient", "sverenc": "klient",
    "uvid": "vid", "videt": "vid", "report": "zprav", "klub": "tym", "oddil": "tym",
    "update": "aktualizac", "updat": "aktualizac",
    "dit": "dite", "ditt": "dite", "det": "dite", "detem": "dite",
    "cenik": "cen", "ucet": "uct",
}


def stem(word: str) -> str:
    """„pravidlem“ → „pravidl“, „pravidel“ → „pravidl“, „zprávy“ → „zprav“."""
    if len(word) > 4:
        for suffix in SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[: -len(suffix)]
                break
    elif len(word) == 4 and word[-1] in VOWELS:
        word = word[:-1]                # krátká slova: týmu → tym, nová → nov, cíle → cil
    # pohyblivé e: pravidel → pravidl, norem → norm, sportovec → sportovc
    if (len(word) > 4 and word[-2] == "e" and word[-1] not in VOWELS
            and word[-3] not in VOWELS):
        word = word[:-2] + word[-1]
    return SAME.get(word, word)


def stems(text: str) -> list[str]:
    return [stem(w) for w in WORD.findall(normalize(text)) if len(w) > 1 and w not in STOP]


K1, B = 1.4, 0.6
TITLE_WEIGHT = 1.6          # shoda s nadpisem a názvem dokumentu váží víc než s textem
DOC_WEIGHT = 1.2            # celek, který se podle slova jmenuje, je o něm celý
KEEP = 0.25                 # pasáž se ukáže, má-li aspoň čtvrtinu skóre té nejlepší
MIN_COVER = 0.5             # nejlepší pasáž musí pokrýt aspoň půlku slov otázky – jinak mimo téma
INTRO_BOOST = 1.5
EXACT_BOOST = 2.0           # nadpis pasáže obsahuje všechna slova otázky (častá otázka)
FAQ_BOOST = 1.25            # … a je to právě častá otázka: odpověď psaná přímo na ni
INTRO_RARE = 0.8            # úvod celku se zvýhodní jen podle slova, které není všude
GENERIC_WEIGHT = 0.25       # obecná slova otázky („přidat“, „nový“, „potřebuju“)
# Slovo, které je skoro v každé pasáži („klient“, „zpráva“), v nadpisu o tématu moc neříká:
# váha shody s nadpisem a s názvem celku se u něj zmenší (plná od této vzácnosti v textech).
RARE_ENOUGH = 2.0
# slova, která říkají, CO chce tazatel dělat, ne O ČEM se ptá
GENERIC = frozenset(stem(w) for w in """
pridat pridam nastavit nastavim udelat udelam zmenit zmenim najit najdu potrebovat potrebuju
chci chtit mohu muzu jde delat dela novy nova nove nejak neco spravne vubec funguje fungovat
chce chceme chteji potrebuje potrebujeme dostat dostanu dat dam mam mame aplikace aplikaci
""".split())


def _idf(df: dict[str, int], n: int) -> dict[str, float]:
    return {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}


class Index:
    def __init__(self, passages: list[Passage]):
        self.passages = passages
        self.by_key = {p.key: p for p in passages}
        self.position = {p.key: i for i, p in enumerate(passages)}
        self.terms: list[dict[str, int]] = []
        self.titles: list[frozenset] = []
        self.doc_titles: list[frozenset] = []
        df: dict[str, int] = {}
        title_df: dict[str, int] = {}
        docs: dict[tuple, frozenset] = {}
        for p in passages:
            tf: dict[str, int] = {}
            for term in stems(p.text):
                tf[term] = tf.get(term, 0) + 1
            title = frozenset(stems(f"{p.source} {p.heading} {p.keywords}"))
            self.terms.append(tf)
            self.titles.append(title)
            whole = (p.doc, p.whole or p.source)
            docs.setdefault(whole, frozenset(stems(whole[1])))
            self.doc_titles.append(docs[whole])
            for term in tf:
                df[term] = df.get(term, 0) + 1
            for term in title:
                title_df[term] = title_df.get(term, 0) + 1
        n = max(len(passages), 1)
        self.idf, self.title_idf = _idf(df, n), _idf(title_df, n)
        doc_df: dict[str, int] = {}
        for title in docs.values():
            for term in title:
                doc_df[term] = doc_df.get(term, 0) + 1
        self.doc_idf = _idf(doc_df, max(len(docs), 1))
        self.length = [sum(tf.values()) for tf in self.terms]
        self.average = (sum(self.length) / n) or 1.0

    def search(self, question: str, limit: int = 6) -> list[Passage]:
        query = list(dict.fromkeys(stems(question)))
        known = [t for t in query if t in self.idf or t in self.title_idf]
        # jen z obecných slov („jak to mám udělat“) se hledat nedá
        if not any(t not in GENERIC for t in known):
            return []
        weight = {t: GENERIC_WEIGHT if t in GENERIC else 1.0 for t in query}
        rare = {t: min(1.0, self.idf.get(t, RARE_ENOUGH) / RARE_ENOUGH) for t in known}
        # do celku se počítají i slova, která nápověda nezná – otázka mimo téma je z nich
        total = sum(weight.values())
        scored, best_cover = [], 0.0
        for i, tf in enumerate(self.terms):
            score, covered = 0.0, 0.0
            for term in known:
                f, in_title = tf.get(term), term in self.titles[i]
                if not f and not in_title:
                    continue
                covered += weight[term]
                if f:
                    norm = f + K1 * (1 - B + B * self.length[i] / self.average)
                    score += weight[term] * self.idf[term] * f * (K1 + 1) / norm
                if in_title:
                    score += weight[term] * TITLE_WEIGHT * self.title_idf[term] * rare[term]
                if term in self.doc_titles[i]:
                    score += weight[term] * DOC_WEIGHT * self.doc_idf[term] * rare[term]
            if score:
                # úvod celku, který se podle slova otázky jmenuje, téma vysvětluje
                # (ne podle slova, které je všude – „klienta“ má v názvu kdejaký dokument)
                if self.passages[i].intro and any(
                        t in self.doc_titles[i] and t not in GENERIC and rare[t] >= INTRO_RARE
                        for t in known):
                    score *= INTRO_BOOST
                # pasáž, která pokryje víc slov otázky, má přednost před tou s jedním
                cover = covered / total
                best_cover = max(best_cover, cover)
                score *= 0.4 + 0.6 * cover
                # nadpis se všemi slovy otázky – typicky přesně ta častá otázka; jde první,
                # ale ostatní pasáže kvůli ní z výběru nevypadnou (práh se bere bez přednosti)
                exact = len(known) > 1 and all(t in self.titles[i] for t in known)
                boost = EXACT_BOOST if exact else 1.0
                if exact and self.passages[i].topic == FAQ:
                    boost *= FAQ_BOOST
                scored.append((score * boost, score, i))
        if not scored or best_cover < MIN_COVER:
            return []
        scored.sort(reverse=True)
        best = max(plain for _, plain, _ in scored)
        return [self.passages[i] for _, plain, i in scored[:limit] if plain >= KEEP * best]


_INDEX: tuple[tuple, Index] | None = None


def _stamp() -> tuple:
    """Kdy se index staví znovu: změna souborů nápovědy nebo stavu jazykového modelu."""
    files = [*DOCS.glob("*.md"), ABOUT, *GUIDE.glob("*.json")]
    newest = max((f.stat().st_mtime for f in files if f.exists()), default=0.0)
    return newest, repr(_about_state())


def index() -> Index:
    """Index nápovědy; postaví se jednou a znovu až po změně souborů."""
    global _INDEX
    stamp = _stamp()
    if _INDEX is None or _INDEX[0] != stamp:
        passages = []
        on = _about_state()["moduly"]
        for path in sorted(DOCS.glob("*.md")):
            if path.name not in SKIP_DOCS and on.get(DOC_MODULES.get(path.name), True):
                passages.extend(_markdown(path))
        passages.extend(_about())
        passages.extend(_guide())
        _INDEX = (stamp, Index(passages))
    return _INDEX[1]


def search(question: str, limit: int = 6) -> list[Passage]:
    return index().search(question, limit=limit)


def passage(key: str) -> Passage | None:
    return index().by_key.get(key)


def faq() -> list[Passage]:
    """Časté otázky v pořadí stránky O aplikaci – každá jednou, s otázkou v nadpisu."""
    out: dict[str, Passage] = {}
    for p in index().passages:
        if p.topic == FAQ and " › " in p.heading:
            out.setdefault(p.heading, p)
    return list(out.values())


def confident(question: str, top: Passage) -> bool:
    """
    Hledání si je jisté: nadpis první pasáže (i se slovy navíc) obsahuje všechna slova
    otázky. Jinak se tazatel nejspíš ptal jinak, než nápověda píše – a běží-li jazykový
    model, vyplatí se nechat ho vybrat z častých otázek (apps.assistant.answer).
    """
    ix = index()
    query = set(stems(question))
    place = ix.position.get(top.key)
    return place is not None and len(query) > 1 and query <= ix.titles[place]


# --- zobrazení pasáže ------------------------------------------------------------------

INLINE = (
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),                 # odkaz → jen text
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\*\*([^*]+)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![*\w])\*([^*\s][^*]*)\*(?![*\w])"), r"<em>\1</em>"),
)


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    for pattern, replacement in INLINE:
        text = pattern.sub(replacement, text)
    return text


def render(text: str) -> str:
    """
    Pasáž (Markdown z dokumentace) → bezpečné HTML: odstavce, seznamy, tabulky, kód.
    Všechno se nejdřív escapuje; značky vznikají jen tady.
    """
    out, paragraph, items, rows, code = [], [], [], [], None
    ordered = False

    def close():
        nonlocal paragraph, items, rows
        if paragraph:
            out.append("<p>" + _inline(" ".join(paragraph)) + "</p>")
        if items:
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{tag}>")
        if rows:
            body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                           for r in rows)
            out.append(f'<div class="asist-tabulka"><table>{body}</table></div>')
        paragraph, items, rows = [], [], []

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if code is None:
                close()
                code = []
            else:
                out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
                code = None
            continue
        if code is not None:
            code.append(raw)
            continue
        stripped = line.strip()
        bullet = re.match(r"^(?:[-*]|(\d+)\.)\s+(.*)$", stripped)
        if not stripped:
            close()
        elif stripped.startswith("|"):
            if paragraph or items:
                close()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):      # oddělovač hlavičky
                rows.append(cells)
        elif bullet and not paragraph:
            if rows or (items and ordered != bool(bullet.group(1))):
                close()
            ordered = bool(bullet.group(1))
            items.append(bullet.group(2))
        elif items and raw.startswith((" ", "\t")):
            items[-1] += " " + stripped                 # pokračování odrážky
        elif stripped.startswith("#"):
            close()
            out.append("<p><strong>" + _inline(stripped.lstrip("# ")) + "</strong></p>")
        else:
            if items or rows:
                close()
            paragraph.append(stripped)
    if code is not None:
        out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
    close()
    return "".join(out)
