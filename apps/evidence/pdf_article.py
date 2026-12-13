"""
Článek z PDF – i bez DOI (Přidat článek → Nahrát PDF; docs/clanky.md).

1. **DOI v samotném PDF.** Většina časopisů ho tiskne na první stranu, často je
   i v metadatech souboru – i když ho člověk nezná. Najde-li ho aplikace, údaje
   stáhne z PubMedu nebo Crossrefu (přesně, bez hádání) a ověří, že název odtud
   v PDF opravdu stojí: DOI na první straně může patřit i citovanému článku.
2. **Bez DOI** (sborník, starší nebo český časopis) nebo bez internetu vypíše
   název, autory, zdroj a rok AI při zpracování článku (apps/evidence/ai_draft.py)
   a tady se ověří, že v textu první strany doslova stojí. Co neověří, označí
   k ověření.
3. **Abstrakt** se vezme přímo z textu za nadpisem „Abstract“ – bez AI.

Do PubMedu ani Crossrefu nejde text PDF – nanejvýš DOI (dohledání údajů).
"""

import re
import unicodedata

from . import lookup

# Název článku, dokud ho AI nevypíše z PDF (jen u článku bez DOI).
PLACEHOLDER = "Článek z PDF: "

DOI_ANY = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)
DOI_LABEL = re.compile(r"(doi\s*[:.]?\s*|doi\.org/)$", re.IGNORECASE)
YEAR = re.compile(r"\b(19[5-9]\d|20\d\d)\b")

# Nadpis abstraktu na začátku řádku, za ním dvojtečka, pomlčka nebo konec řádku
# („Abstract:“, „ABSTRACT“, Elsevier „a b s t r a c t“, česky „Abstrakt“, „Souhrn“).
ABSTRACT_HEADING = re.compile(
    r"(?:^|\n)[ \t]*(?:abstract|abstrakt|summary|souhrn|a b s t r a c t)[ \t]*(?:[:.\-–—][ \t]*|\n)",
    re.IGNORECASE)
ABSTRACT_END = re.compile(
    r"\n\s*(?:(?:key\s*words?|keywords|index terms|introduction|1\.?\s*introduction|"
    r"klíčová slova|klicova slova|úvod|uvod|citation|received|accepted|published|"
    r"article history|abbreviations)\b|©|copyright)", re.IGNORECASE)
MIN_ABSTRACT = 300
MAX_ABSTRACT = 4000
FIRST_PAGE_CHARS = 8000      # abstrakt bývá na první straně – dál se nehledá


# --- DOI ------------------------------------------------------------------------------------

def _clean_doi(raw: str) -> str:
    return raw.rstrip(".,;:)]}'\"").strip()


def find_doi(meta: list[str], first: str) -> tuple[str, bool]:
    """
    DOI článku z metadat souboru a první strany: (DOI, jistota). Jisté je DOI
    z metadat nebo s popiskem („doi:“, „doi.org/“); bez popisku může patřit
    i citovanému článku, proto ho aplikace ověří podle názvu.
    """
    for value in meta:
        if match := DOI_ANY.search(value):
            return _clean_doi(match.group(0)), True
    labelled, plain = "", ""
    for match in DOI_ANY.finditer(first):
        doi = _clean_doi(match.group(0))
        before = first[max(0, match.start() - 12):match.start()]
        if DOI_LABEL.search(before) and not labelled:
            labelled = doi
        elif not plain:
            plain = doi
    if labelled:
        return labelled, True
    return plain, False


# --- porovnání textu ------------------------------------------------------------------------

def norm(text: str) -> str:
    """Malá písmena bez diakritiky, slova oddělená mezerou; rozdělená slova („perfor-\\nmance“) spojí."""
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text or "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _words(text: str) -> list[str]:
    return [w for w in norm(text).split() if len(w) > 3 or w.isdigit()]


def title_in(title: str, text: str, *, share: float = 0.8) -> bool:
    """Stojí název v textu? Stačí většina jeho slov (PDF občas slovo rozdělí nebo slije)."""
    words = _words(title)
    if not words:
        return False
    haystack = set(norm(text).split())
    return sum(w in haystack for w in words) >= max(1, round(share * len(words)))


def same_title(a: str, b: str) -> bool:
    """Stejný článek podle názvu (bez ohledu na velikost písmen, diakritiku a interpunkci)."""
    return bool(norm(a)) and norm(a) == norm(b)


def heuristic_abstract(first: str) -> str:
    """Abstrakt z textu první strany: za nadpisem „Abstract“ po klíčová slova nebo úvod."""
    first = (first or "")[:FIRST_PAGE_CHARS]
    match = ABSTRACT_HEADING.search(first)
    if not match:
        return ""
    rest = first[match.end():match.end() + MAX_ABSTRACT + 500]
    if end := ABSTRACT_END.search(rest):
        rest = rest[:end.start()]
    rest = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", rest)
    text = " ".join(rest.split())
    if len(text) < MIN_ABSTRACT:
        return ""
    return text[:MAX_ABSTRACT].rsplit(" ", 1)[0] if len(text) > MAX_ABSTRACT else text


def sentences_in(text: str, source: str, *, share: float = 0.8) -> bool:
    """Je text (abstrakt od AI) doslova v PDF? Stačí většina vět – PDF věty občas rozdělí."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text or "") if len(_words(p)) >= 4]
    if not parts:
        return False
    haystack = norm(source)
    return sum(norm(p) in haystack for p in parts) >= max(1, round(share * len(parts)))


# --- údaje článku od AI → ověření ------------------------------------------------------------

def verify_biblio(data: dict, first: str, abstract: str = "") -> tuple[dict, list[str]]:
    """
    Údaje, které AI vypsala z PDF (název, autoři, zdroj, rok, abstrakt), porovnané
    s textem první strany. Vrátí údaje a popisky těch, které v textu nenašla –
    ty se ukážou k ověření. Abstrakt z textu (``abstract``) má přednost před
    abstraktem od AI, který platí jen tehdy, když v PDF doslova stojí.
    """
    out = dict(data)
    unverified = []
    haystack = set(norm(first).split())
    if out.get("nazev") and not title_in(out["nazev"], first):
        unverified.append("název")
    if authors := out.get("autori"):
        surnames = [norm(a).split()[0] for a in authors.split(",") if norm(a).split()]
        found = sum(s in haystack for s in surnames)
        if surnames and found < max(1, round(0.5 * len(surnames))):
            unverified.append("autoři")
    if out.get("zdroj") and not title_in(out["zdroj"], first, share=0.6):
        unverified.append("časopis / sborník")
    if (year := out.get("rok")) and str(year) not in YEAR.findall(first or ""):
        unverified.append("rok")
    if abstract:
        out["abstrakt"] = abstract
    elif out.get("abstrakt") and not sentences_in(out["abstrakt"], first):
        out["abstrakt"] = ""                     # přepsaný nebo vymyšlený abstrakt se nepoužije
    return out, unverified


# --- identifikace podle DOI z PDF ------------------------------------------------------------

def identify(content) -> dict:
    """
    Údaje článku podle DOI v PDF. Vrací slovník:
    ``found`` – údaje z PubMedu/Crossrefu (ověřené podle názvu) nebo None,
    ``doi`` – DOI, které má smysl u článku uložit (i když dohledání nešlo – offline),
    ``note`` – proč se údaje nedohledaly (pro hlášku uživateli).
    """
    doi, sure = find_doi(content.meta, content.first)
    if not doi:
        return {"found": None, "doi": "", "note": "V PDF jsem nenašel DOI."}
    try:
        found = lookup.lookup(doi)
    except lookup.LookupError_ as exc:
        # Bez internetu se DOI uloží, jen když je jisté (metadata nebo popisek „doi:“).
        return {"found": None, "doi": doi if sure else "", "note": str(exc)}
    if not title_in(found.get("title", ""), content.first + "\n" + content.meta_title):
        return {"found": None, "doi": "",
                "note": f"DOI {doi} z PDF patří jinému článku – údaje vypíše AI."}
    return {"found": found, "doi": found.get("doi") or doi, "note": ""}


def placeholder_title(content, filename: str) -> str:
    """Prozatímní název článku bez DOI: název z metadat (když v PDF stojí), jinak jméno souboru."""
    title = (content.meta_title or "").strip()
    if (title and len(_words(title)) >= 3 and not title.lower().startswith("microsoft")
            and title_in(title, content.first)):
        return title[:500]
    return (PLACEHOLDER + (filename or "bez názvu"))[:300]


def is_placeholder(title: str) -> bool:
    return (title or "").startswith(PLACEHOLDER)


def duplicate_of(article, title: str = ""):
    """Jiný článek v knihovně se stejným názvem (článek bez DOI se jinak pozná těžko)."""
    from .models import Article

    title = title or article.title
    if not norm(title) or is_placeholder(title):
        return None
    others = Article.objects.exclude(pk=article.pk).only("pk", "title")
    return next((other for other in others if same_title(other.title, title)), None)


# --- doplnění článku ------------------------------------------------------------------------

LOOKUP_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid", "url", "abstract",
                 "evidence_level")


def fill_from_lookup(article, found: dict, *, only_empty: bool) -> list[str]:
    """
    Údaje z PubMedu/Crossrefu → článek (jen prázdná pole, nebo všechna u nového
    článku). Jsou přesné a ověřené podle názvu v PDF, proto se uloží rovnou –
    stejně jako po „Doplnit údaje“ podle DOI. Vrátí změněná pole.
    """
    changed = []
    for name in LOOKUP_FIELDS:
        value = found.get(name)
        if value in (None, ""):
            continue
        current = getattr(article, name)
        if only_empty and current and not (name == "title" and is_placeholder(current)):
            continue
        if name == "journal":
            value = str(value)[:300]
        setattr(article, name, value)
        changed.append(name)
    return changed


def missing_biblio(article) -> bool:
    """Chybí článku údaje, které AI umí vypsat z první strany PDF (název, autoři, zdroj, rok)?"""
    return (not article.title or is_placeholder(article.title) or not article.authors
            or not article.journal or not article.year)


def complete_from_pdf(article, content) -> dict:
    """
    Před zpracováním AI: článek bez DOI a PMID se pokusí poznat podle DOI v PDF
    (údaje z PubMedu/Crossrefu se doplní do prázdných polí), abstrakt vezme
    z textu PDF. Vrátí ``first`` – text prvních stran pro AI, když údaje pořád
    chybějí (jinak "") – a ``note`` pro hlášku.
    """
    note = ""
    if not (article.doi or article.pmid):
        info = identify(content)
        if info["found"]:
            fill_from_lookup(article, info["found"], only_empty=True)
            note = f"Údaje doplněny podle DOI z PDF ({info['found'].get('source', 'PubMed')})."
        elif info["doi"] and not article.doi:
            article.doi = info["doi"]
    if not article.abstract.strip() and (found := heuristic_abstract(content.first)):
        article.abstract = found
    return {"first": content.first if missing_biblio(article) else "", "note": note}

