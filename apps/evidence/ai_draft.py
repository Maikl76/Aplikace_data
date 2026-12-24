"""
Zpracování článku pomocí AI – jedno tlačítko „Uložit a zpracovat pomocí AI“.

Běží na pozadí ve dvou krocích za sebou (celý článek trvá desítky sekund až minuty):

1. **Čtení článku** – model dostane celý text (z nahraného nebo uloženého PDF),
   jinak abstrakt, a to jen jednou. Navrhne hlavní zjištění, omezení, úroveň
   evidence, populaci a seznam veličin, které studie měřila (s jednotkou, testem
   a doslovnou větou z článku). Článku bez údajů (z PDF bez DOI) vypíše i název,
   autory, zdroj a rok – aplikace ověří, že v textu první strany stojí
   (apps/evidence/pdf_article.py).
2. **Porovnání s katalogem** – model už nedostane celý článek, jen výsledek kroku 1
   a katalog pracoviště. Vybere ukazatele, testy a pravidla, u kterých se má článek
   použít, a veličiny, které v katalogu chybějí, vrátí jako návrh nového ukazatele
   (s testem a produktem, do kterého by patřil).

Návrh se uloží zvlášť (Article.ai_draft) a do polí článku se dostane, až ho
kurátor zkontroluje a uloží – zprávy do té doby pracují s tím, co v článku
bylo. Čísla, která v textu článku nejsou, se vypíšou k ověření. Když krok 2
selže, výsledek kroku 1 zůstane.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Article, EvidenceLevel

logger = logging.getLogger(__name__)

MAX_PDF_MB = 30

PROMPT = """Jsi kurátor knihovny vědeckých článků laboratoře funkční diagnostiky \
na fakultě tělesné výchovy a sportu. Z textu článku připravíš NÁVRH podkladu, \
který kurátor zkontroluje. Podklad pak dostává jazykový model, který píše \
zprávy z testování sportovců a smí se o článek opřít jen přes tento podklad.

Odpověz POUZE jedním objektem JSON, bez dalšího textu, s klíči:
- "hlavni_zjisteni": 1–3 věty česky – co studie zjistila a co to znamená pro \
testování nebo trénink sportovců. Konkrétně a prakticky; uveď klíčová čísla \
(korelace, rozdíly, procenta).
- "omezeni": 1–3 věty česky – omezení, na která upozorňují autoři, a zjevná \
omezení designu (velikost vzorku, populace, korelační design, způsob měření).
- "uroven_dukazu": jedna z hodnot "meta" (metaanalýza, systematický přehled), \
"rct" (randomizovaná studie), "cohort" (kohortová), "cross" (průřezová), \
"case" (kazuistika), "expert" (stanovisko), nebo "".
- "populace": objekt s klíči "sport" (česky, např. "tenis"), "pohlavi" \
("M" muži, "F" ženy, "B" obě, "" neuvedeno), "vek_od" a "vek_do" (celá čísla \
nebo null), "uroven" (česky, např. "výkonnostní junioři"), "velikost_vzorku" \
(celé číslo nebo null).
- "mereno": seznam (nejvýš 12) veličin, které studie měřila nebo vyhodnocovala \
jako výsledek. Každá je objekt s klíči "nazev" (česky, krátce, např. "výška \
výskoku"), "v_clanku" (jak ji nazývá článek), "jednotka" (např. "cm", "s", \
"N/kg", nebo ""), "test" (čím a jak se měřila, česky, např. "countermovement \
jump na silové plošině"), "lepsi" ("vyssi", když je u sportovce žádoucí vyšší \
hodnota, "nizsi", když nižší, jinak "") a "citace" (jedna věta z textu článku \
doslova, ve které se veličina měří nebo uvádí).
- "prahy": seznam (nejvýš 5) HRANIC PRO ROZHODNUTÍ, které článek uvádí – hodnota \
nebo stranový rozdíl, od kterého autoři spojují výsledek s rizikem, výkonem nebo \
doporučením (např. „poměr pod 0,75 souvisel s vyšším rizikem zranění“). Každá je \
objekt s klíči "velicina" (název z "mereno"), "druh" ("hodnota"; "asymetrie" – \
rozdíl stran v %; "zmena" – změna mezi dvěma měřeními), "operator" ("<", "<=", \
">", ">="), "prah" (číslo, jak stojí v článku), "jednotka", "vyznam" (česky \
jednou větou, co překročení hranice znamená) a "citace" (věta z textu článku \
doslova, ve které hranice stojí). Průměry skupin ani výsledky bez hranice sem \
nepatří; když článek hranici neuvádí, je seznam prázdný.
- "poznatky": seznam (nejvýš 4) poznatků, které článek svými výsledky dokládá. \
Každý je objekt s klíči "druh" ("naroky" – schopnost souvisí s výkonem ve sportu \
nebo ji lepší sportovci mají vyšší; "trenink" – určitý trénink schopnost zlepšil), \
"schopnost" (česky, např. „výbušná síla dolních končetin“), "zjisteni" (česky \
1–2 věty s čísly ze studie a s tím, kdo ve studii byl), "pro_klienta" (česky \
jedna věta pro sportovce nebo trenéra, bez čísel a bez dávkování) a "citace" \
(věta z textu článku doslova, která poznatek dokládá). Úvod, hypotézy ani obecná \
tvrzení nestačí; když takový poznatek v článku není, je seznam prázdný.
- "spolehlivost": seznam (nejvýš 6) čísel spolehlivosti měření, která článek uvádí. \
Každé je objekt s klíči "velicina" (název z "mereno"), "statistika" ("MDC"; "SEM"; \
"TE" – typická chyba; "ICC"; "CV"; "SWC"; "SD" – směrodatná odchylka mezi sportovci), \
"hodnota" (číslo, jak stojí v článku), "jednotka", "populace" (kdo byl měřen: sport, \
pohlaví, věk, n) a "citace" (věta z textu článku doslova, ve které číslo stojí).
- "referencni_hodnoty": seznam (nejvýš 10) hodnot skupin sportovců z textu i z tabulek, \
které mohou sloužit jako norma (průměr ± SD nebo percentily skupiny). Každá je objekt \
s klíči "velicina" (název z "mereno"), "skupina" (kdo: sport, pohlaví, věk, úroveň, n – \
slovy), "sport" (sport skupiny česky, nebo ""), "pohlavi" ("M", "F", nebo ""), "vek_od" \
a "vek_do" (celá čísla, jen když text uvádí rozpětí nebo kategorii, jinak null), "uroven" \
(úroveň sportovců slovy, nebo ""), "hmotnost_od" a "hmotnost_do" (kg, jen když je skupina \
vymezená hmotností, jinak null), "n" (počet sportovců ve skupině, nebo null), "prumer" \
(číslo, nebo null), "sd" (směrodatná odchylka, číslo nebo null), "percentily" (objekt \
percentil → hodnota, např. {"25": 31.2, "50": 35.0, "75": 38.9}, když je článek uvádí, \
jinak {}), "jednotka", "zdroj" ("tabulka", když čísla stojí v tabulce, jinak "text") \
a "citace" (věta nebo řádek tabulky z textu článku doslova, kde čísla stojí).
- "zduvodneni": seznam (nejvýš 6) míst, kde článek dokládá METODIKU testu, který \
studie použila – podklad, proč laboratoř test používá a jak ho provádí. Každé je \
objekt s klíči "test" (čím se měřilo, česky, jako "test" u "mereno"), "velicina" \
(název z "mereno", nebo ""), "druh" ("proc" – co test měří a proč na tom záleží: \
platnost testu, souvislost s výkonem nebo se zraněním; "postup" – jak se test \
provádí: rozcvičení, poloha, počet pokusů, pauzy, který pokus se bere), "tvrzeni" \
(česky jedna věta, co článek o testu dokládá; čísla jen ta, která stojí ve větě \
z článku) a "citace" (věta z textu článku doslova). Spolehlivost měření sem nepatří \
(je v "spolehlivost"); když článek metodiku testu nedokládá, je seznam prázdný."""

PROMPT_BIBLIO = """
- "udaje": údaje článku, jak stojí na jeho první straně – objekt s klíči \
"nazev" (přesný název článku), "autori" (příjmení a iniciály, oddělené čárkou), \
"zdroj" (časopis nebo sborník) a "rok" (rok vydání, celé číslo nebo null)\
{abstrakt}."""

PROMPT_BIBLIO_ABSTRACT = """, "abstrakt" (abstrakt doslovně, jak stojí v textu, \
nebo "", když ho článek nemá)"""

PROMPT_RULES = """

Pravidla:
1. Vycházej jen z dodaného textu. Nic nedomýšlej a nepřidávej znalosti odjinud.
2. Čísla uváděj jen ta, která v textu jsou, a přesně jak tam jsou; desetinnou \
tečku převeď na čárku.
3. Věk od a do vyplň, jen když text uvádí rozpětí nebo věkovou kategorii; když \
uvádí jen průměr ± SD, nech null.
4. Doporučení autorů, která jdou nad rámec jejich dat, označ slovy „autoři \
doporučují“.
5. Piš věcně, bez úvodních frází („Tato studie…“).
6. Do "mereno" nepatří charakteristiky vzorku (věk, výška, hmotnost), pokud je \
studie nevyhodnocuje jako výsledek.
7. Věty v "citace" u "prahy", "poznatky", "spolehlivost", "referencni_hodnoty" \
a "zduvodneni" opiš z textu přesně, v jazyce článku – aplikace je v textu vyhledá \
a položku bez nalezené věty (nebo bez čísla ve větě) zahodí.
8. Tabulka může být v textu zapsaná po řádcích se svislými čarami („| Jump height \
(cm) | 34.2 | 4.1 |“; první řádek je záhlaví sloupců). Hodnotu přiřaď podle záhlaví \
sloupce a jako "citace" opiš celý řádek tabulky."""


def prompt(*, biblio: bool = False, abstract: bool = False) -> str:
    """Pokyny pro krok 1; s ``biblio`` model vypíše i údaje článku (PDF bez DOI)."""
    extra = (PROMPT_BIBLIO.format(abstrakt=PROMPT_BIBLIO_ABSTRACT if abstract else "")
             if biblio else "")
    return PROMPT + extra + PROMPT_RULES


SOURCE_PDF = "celý text článku (PDF)"
SOURCE_ABSTRACT = "abstrakt"


class DraftError(Exception):
    """Návrh nejde připravit – uživatel se musí dozvědět proč."""


# ---------------------------------------------------------------------------
# Zdrojový text
# ---------------------------------------------------------------------------

FIRST_PAGES = 2          # z kolika prvních stran se článek pozná (název, autoři, DOI, abstrakt)


@dataclass
class PdfContent:
    """Co aplikace z PDF vytáhne sama, bez internetu."""

    text: str                                   # celý text bez literatury a formalit – pro AI
    first: str = ""                             # text prvních stran bez literatury – identifikace
    meta: list = field(default_factory=list)    # hodnoty z metadat souboru (název, DOI…)
    meta_title: str = ""                        # název z metadat souboru (bývá i nesmyslný)


def read_pdf(file) -> PdfContent:
    """Text, první strany a metadata PDF. Sken bez textové vrstvy má text prázdný."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    # PDF z vydavatelů bývají drobně poškozená; pypdf to zvládne, jen o tom píše do logu.
    logging.getLogger("pypdf").setLevel(logging.ERROR)

    try:
        file.seek(0)
        reader = PdfReader(file)
        pages = [(page.extract_text() or "") for page in reader.pages]
    except (PdfReadError, ValueError, OSError) as exc:
        raise DraftError("PDF se nepodařilo přečíst – je soubor v pořádku?") from exc
    finally:
        file.seek(0)
    meta, title = _pdf_meta(reader)
    first = "\n".join(pages[:FIRST_PAGES]).replace("\r", "")
    if refs := REFERENCES.search(first):
        # krátký příspěvek: literatura už na 2. straně – DOI a názvy citovaných článků
        # by se pletly s článkem samotným
        first = first[:refs.start()]
    return PdfContent(text=clean_text("\n".join(pages)), first=first, meta=meta,
                      meta_title=title)


def _pdf_meta(reader) -> tuple[list[str], str]:
    """Hodnoty z metadat souboru (Info i XMP). Bývají neúplná – nic se z nich nevyžaduje."""
    values, title = [], ""
    try:
        info = reader.metadata or {}
        values += [str(v).strip() for v in info.values() if isinstance(v, str) and v.strip()]
        title = str(info.get("/Title") or "").strip()
    except Exception:  # poškozená metadata nevadí – článek se přečte i bez nich
        pass
    try:
        xmp = reader.xmp_metadata
        if xmp is not None:
            values.append(xmp.stream.get_data().decode("utf-8", "ignore"))
    except Exception:
        pass
    return values, title


def pdf_text(file) -> str:
    """Text z PDF. Sken bez textové vrstvy vrátí prázdný řetězec."""
    return read_pdf(file).text


# Nadpis seznamu literatury – i jako nadpis v markdownu („## 7. References“ z Doclingu).
REFERENCES = re.compile(r"\n\s*(?:#{1,6}\s*)?\**(?:\d{1,2}\.?\s+)?(References|REFERENCES|"
                        r"Bibliography|Literature cited|Literatura|Seznam literatury)\**\s*\n")


# Závěrečné části článku, které o výsledcích nic neříkají (hlavně u MDPI,
# Frontiers…): příspěvky autorů, financování, etika, dostupnost dat, střet zájmů.
BACK_MATTER = re.compile(
    r"\n\s*(?:#{1,6}\s*)?\**(Author Contributions|Funding|Institutional Review Board Statement|"
    r"Informed Consent Statement|Data Availability Statement|Acknowledge?ments?|"
    r"Conflicts? of Interest|Declaration of Competing Interest|Abbreviations|"
    r"Supplementary Materials|Publisher.s Note)\**\s*[:.\n]", re.IGNORECASE)


def clean_text(text: str) -> str:
    """Bez seznamu literatury a závěrečných formalit (modelu nic neřeknou)."""
    text = text.replace("\r", "")
    matches = list(REFERENCES.finditer(text))
    if matches and matches[-1].start() > len(text) * 0.4:
        text = text[:matches[-1].start()]
    tail = [m.start() for m in BACK_MATTER.finditer(text) if m.start() > len(text) * 0.6]
    if tail:
        text = text[:min(tail)]
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def check_pdf(upload) -> None:
    if not upload.name.lower().endswith(".pdf"):
        raise DraftError("Nahrajte článek jako PDF.")
    if upload.size > MAX_PDF_MB * 1024 * 1024:
        raise DraftError(f"PDF je větší než {MAX_PDF_MB} MB.")


MIN_PDF_TEXT = 500       # kratší text z PDF = sken bez textové vrstvy (nebo prázdná stránka)


def pdf_source(article, uploaded=None) -> PdfContent | None:
    """
    Obsah PDF článku s textem: nahrané PDF → uložené PDF; None, když žádné nemá text.
    U uloženého PDF platí text, který aplikace přečetla a uložila při zpracování
    (Docling: tabulky, sken – pdf_reader), když k tomuto PDF patří.
    """
    from . import pdf_reader

    for file in (uploaded, article.pdf or None):
        if file is None:
            continue
        if file is article.pdf:
            file.open("rb")
        try:
            content = read_pdf(file)
            if file is article.pdf and pdf_reader.stored(article, file) is not None:
                content.text = article.pdf_text
        finally:
            if file is article.pdf:
                file.close()
        if len(content.text) > MIN_PDF_TEXT:
            return content
    return None


def source_for(article, uploaded=None, *, abstract_only=False) -> tuple[str, str]:
    """Z čeho bude model vycházet: nahrané PDF → uložené PDF → abstrakt."""
    if abstract_only and not article.abstract.strip():
        raise DraftError("Článek nemá abstrakt – vložte ho, nebo nechte model číst PDF.")
    if not abstract_only and (content := pdf_source(article, uploaded)) is not None:
        return content.text, SOURCE_PDF
    if article.abstract.strip():
        return article.abstract.strip(), SOURCE_ABSTRACT
    if uploaded is not None or article.pdf:
        raise DraftError("PDF neobsahuje text (asi je to sken) a článek nemá abstrakt. "
                         "Vložte abstrakt, nebo nahrajte PDF s textem.")
    raise DraftError("Model nemá z čeho vycházet: nahrajte PDF článku, nebo vyplňte abstrakt.")


# ---------------------------------------------------------------------------
# Zpracování: krok 1 čte článek, krok 2 ho porovná s katalogem
# ---------------------------------------------------------------------------

PART_PDF = "pdf"          # Article.ai_writing_part: aplikace čte PDF Doclingem (tabulky, sken)
PART_READING = "cteni"    # Article.ai_writing_part: AI čte článek (krok 1 ze 2)
PART_CATALOG = "katalog"  # AI porovnává článek s katalogem pracoviště (krok 2 ze 2)
PART_TOPICS = "temata"    # klíč návrhu ukazatelů, testů a pravidel v Article.ai_draft
STALL_FACTOR = 4          # nejvýš čtyři dotazy na model: dva kroky, u každého druhý pokus
SOURCE_READING = "výsledek čtení článku"   # z čeho vybírá krok 2


def _store_failure(article_pk: int, message: str, model: str) -> None:
    """
    Zpracování selhalo. V kroku 2 zůstane výsledek kroku 1 a chyba se ukáže
    u témat (krok „Kdy se článek použije“), jinak chyba celého návrhu.
    """
    article = Article.objects.filter(pk=article_pk).first()
    if article is None:
        return
    failed = {"chyba": message[:500], "model": model}
    draft = article.ai_draft or {}
    if article.ai_writing_part == PART_CATALOG and "hlavni_zjisteni" in draft:
        failed = {**draft, PART_TOPICS: failed}
    Article.objects.filter(pk=article_pk).update(ai_draft=failed, ai_writing_started_at=None,
                                                 ai_writing_part="")


def start(article, *, model: str | None, text: str, source: str, organization=None,
          first: str = "", read_pdf: bool = False) -> None:
    """
    Zahájí zpracování článku – na pozadí, bez LLM_BACKGROUND (testy) hned.
    ``first`` = surový text prvních stran PDF, když článku chybějí údaje (název,
    autoři, zdroj, rok): AI je při čtení vypíše a aplikace je ověří.
    ``read_pdf`` = nejdřív přečíst uložené PDF Doclingem (tabulky, sken; pdf_reader.pending)
    – je to pomalé, proto až na pozadí. ``text`` pak slouží, jen když Docling selže.
    """
    from apps.reports import llm
    from apps.reports.ai_models import default_model

    if not llm.is_enabled():
        raise DraftError("Jazykový model není zapnutý (LLM_ENABLED).")
    if article.ai_writing:
        raise DraftError("AI článek právě zpracovává – počkejte, až skončí.")
    model = model or default_model()
    Article.objects.filter(pk=article.pk).update(
        ai_writing_model=model, ai_writing_started_at=timezone.now(),
        ai_writing_part=PART_PDF if read_pdf else PART_READING)
    organization_id = getattr(organization, "pk", None)

    def job():
        return process(article.pk, model, text, source, organization_id, first=first,
                       read_pdf=read_pdf)

    if not settings.LLM_BACKGROUND:
        job()
        return
    import threading

    def run():
        from django.db import connection

        try:
            job()
        except Exception as exc:  # nic nesmí nechat článek viset ve stavu „zpracovává“
            logger.exception("Zpracování článku %s selhalo", article.pk)
            _store_failure(article.pk, str(exc), model)
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())


def process(article_pk: int, model: str, text: str, source: str,
            organization_id: int | None = None, *, first: str = "",
            read_pdf: bool = False) -> dict:
    """
    Celé zpracování. Výsledek kroku 1 se uloží hned – když krok 2 selže nebo se
    nedokončí, nepřijde se o něj. S ``read_pdf`` nejdřív Docling přečte uložené PDF.
    """
    if read_pdf:
        text, source, first = _read_stored_pdf(article_pk, text, source, first)
        if not text:
            failed = {"chyba": "PDF nejde přečíst ani pomocí OCR a článek nemá abstrakt – "
                               "vložte abstrakt, nebo nahrajte PDF s textem.", "model": model}
            Article.objects.filter(pk=article_pk).update(
                ai_draft=failed, ai_writing_started_at=None, ai_writing_part="")
            return failed
        Article.objects.filter(pk=article_pk).update(ai_writing_part=PART_READING)
    draft = write(article_pk, model, text, source, first=first)
    if "chyba" in draft:
        Article.objects.filter(pk=article_pk).update(
            ai_draft=draft, ai_writing_started_at=None, ai_writing_part="")
        return draft
    draft, basis = split_basis(draft)
    updates = {"ai_draft": draft, "ai_writing_part": PART_CATALOG}
    if keep := _better_basis(article_pk, basis):
        draft = {**draft, "podklady_ponechany": keep}
        updates["ai_draft"] = draft
    else:
        updates["ai_podklady"] = basis
    if reopened := _reopened(article_pk):
        updates["nalezy"] = reopened
    Article.objects.filter(pk=article_pk).update(**updates)
    try:
        topics = write_topics(article_pk, model, draft, organization_id)
    except Exception as exc:  # krok 2 nesmí shodit výsledek kroku 1
        logger.exception("Porovnání článku %s s katalogem selhalo", article_pk)
        topics = {"chyba": str(exc)[:500], "model": model}
    draft = {**draft, PART_TOPICS: topics}
    Article.objects.filter(pk=article_pk).update(
        ai_draft=draft, ai_writing_started_at=None, ai_writing_part="")
    return draft


def _reopened(article_pk: int) -> dict | None:
    """Znovu přečtený článek zase čeká na člověka; rozhodnutí o nálezech zůstanou."""
    data = Article.objects.filter(pk=article_pk).values_list("nalezy", flat=True).first()
    return {**data, "hotovo": None} if isinstance(data, dict) and data.get("hotovo") else None


def _read_stored_pdf(article_pk: int, text: str, source: str,
                     first: str) -> tuple[str, str, str]:
    """
    Docling přečte uložené PDF (text se u článku uloží). U skenu, kterému chybějí údaje,
    dá i začátek textu (první strany), ze kterého je AI vypíše. Když ani tak text není,
    zbude abstrakt; prázdný text = nemá z čeho číst.
    """
    from . import pdf_article, pdf_reader

    article = Article.objects.get(pk=article_pk)
    if not article.pdf:                       # PDF mezitím smazané – zbývá, co už je
        return text, source, first
    try:
        reading = pdf_reader.read_article(article)
    except (OSError, ValueError):             # soubor zmizel z disku
        return text, source, first
    if not first and reading.first and pdf_article.missing_biblio(article):
        first = reading.first
    if len(reading.text) > MIN_PDF_TEXT:
        return reading.text, SOURCE_PDF, first
    if len(text) > MIN_PDF_TEXT:
        return text, source, first
    if article.abstract.strip():
        return article.abstract.strip(), SOURCE_ABSTRACT, first
    return "", source, first


def _header(article, draft: dict | None = None) -> str:
    """Název, autoři a zdroj pro model – u článku z PDF bez DOI z údajů, které vypsala AI."""
    from .pdf_article import is_placeholder

    biblio = (draft or {}).get("udaje") or {}
    title = "" if is_placeholder(article.title) else article.title
    title = title or biblio.get("nazev") or ""
    authors = article.authors or biblio.get("autori") or ""
    journal = article.journal or biblio.get("zdroj") or ""
    year = article.year or biblio.get("rok") or ""
    header = f"Název: {title}\n" if title else ""
    if authors:
        header += f"Autoři: {authors}\n"
    if journal or year:
        header += f"Časopis: {journal} {year}".rstrip() + "\n"
    return header


def _chat(messages, model, parse, again: str):
    """Dotaz na model; když neodpoví platným JSON, zeptá se napodruhé (menší modely to opraví)."""
    from apps.reports import llm

    reply = llm.chat(messages, model=model, temperature=0.2)
    try:
        return reply, parse(reply.text)
    except DraftError:
        messages = messages + [{"role": "assistant", "content": reply.text},
                               {"role": "user", "content": again}]
        seconds = reply.seconds
        reply = llm.chat(messages, model=model, temperature=0.2)
        reply.seconds += seconds
        return reply, parse(reply.text)


def write(article_pk: int, model: str, text: str, source: str, *, first: str = "") -> dict:
    """Krok 1: model přečte článek (celý text jen jednou). Chyba → {"chyba", "model"}."""
    from apps.reports import llm

    from . import pdf_article

    article = Article.objects.get(pk=article_pk)
    biblio = bool(first)
    found_abstract = pdf_article.heuristic_abstract(first) if biblio else ""
    need_abstract = biblio and not article.abstract.strip() and not found_abstract
    header = _header(article)
    messages = [
        {"role": "system", "content": prompt(biblio=biblio, abstract=need_abstract)},
        {"role": "user", "content": f"{header}\nZdroj: {source}\n\n{text}"},
    ]
    try:
        reply, data = _chat(messages, model, lambda t: parse_reply(t, biblio=biblio),
                            "Odpověz znovu, POUZE platným objektem JSON se stejnými klíči, "
                            "bez dalšího textu.")
    except (llm.LLMError, DraftError) as exc:
        return {"chyba": str(exc)[:500], "model": model}
    draft = {**data, "model": reply.model, "zdroj": source, "sekund": round(reply.seconds),
             "cisla_k_overeni": unsupported_numbers(
                 f"{data['hlavni_zjisteni']}\n{data['omezeni']}", text + "\n" + header),
             "vytvoreno": timezone.now().isoformat()}
    # Věta z článku u měřené veličiny platí, jen když v textu doslova stojí.
    haystack = pdf_article.norm(text)
    for item in draft["mereno"]:
        if item["citace"] and pdf_article.norm(item["citace"]) not in haystack:
            item["citace"] = ""
    # Hranice a poznatky bez věty z článku (nebo hranice, která ve větě není) se zahodí.
    kept, draft["podklady_zahozeno"] = verify_basis({k: draft[k] for k in BASIS_PARTS},
                                                    haystack)
    draft.update(kept)
    if biblio:
        draft["udaje"], draft["udaje_k_overeni"] = pdf_article.verify_biblio(
            data.get("udaje") or {}, first, found_abstract)
    return draft


def _json_value(text: str):
    """JSON z odpovědi modelu – i když ho model obalí do ```json … ```."""
    start_, end = text.find("{"), text.rfind("}")
    if start_ < 0 or end <= start_:
        raise DraftError("Model neodpověděl ve formátu JSON.")
    try:
        return json.loads(text[start_:end + 1])
    except json.JSONDecodeError as exc:
        raise DraftError("Model odpověděl neplatným JSON.") from exc


def parse_reply(text: str, *, biblio: bool = False) -> dict:
    """Hlavní zjištění, omezení, úroveň evidence, populace, měřené veličiny (a údaje článku)."""
    data = _json_value(text)
    if not isinstance(data, dict) or not str(data.get("hlavni_zjisteni") or "").strip():
        raise DraftError("V odpovědi modelu chybí hlavní zjištění.")
    population = data.get("populace") if isinstance(data.get("populace"), dict) else {}
    level = str(data.get("uroven_dukazu") or "").strip().lower()
    sex = str(population.get("pohlavi") or "").strip().upper()[:1]
    out = {
        "hlavni_zjisteni": str(data["hlavni_zjisteni"]).strip(),
        "omezeni": str(data.get("omezeni") or "").strip(),
        "uroven_dukazu": level if level in EvidenceLevel.values else "",
        "populace": {
            "sport": str(population.get("sport") or "").strip()[:120],
            "pohlavi": sex if sex in ("M", "F", "B") else "",
            "vek_od": _whole(population.get("vek_od")),
            "vek_do": _whole(population.get("vek_do")),
            "uroven": str(population.get("uroven") or "").strip()[:60],
            "velikost_vzorku": _whole(population.get("velikost_vzorku")),
        },
        "mereno": _measured(data.get("mereno")),
        "prahy": _thresholds(data.get("prahy")),
        "poznatky": _insights(data.get("poznatky")),
        "spolehlivost": _reliability(data.get("spolehlivost")),
        "referencni_hodnoty": _reference_values(data.get("referencni_hodnoty")),
        "zduvodneni": _justifications(data.get("zduvodneni")),
    }
    if biblio:
        out["udaje"] = _biblio(data.get("udaje"))
    return out


MAX_MEASURED = 12


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _measured(items) -> list[dict]:
    """Veličiny, které studie měřila (krok 1) – jen s názvem, každá jednou."""
    out, seen = [], set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("nazev") or item.get("název"), 120)
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        better = str(item.get("lepsi") or item.get("lepší") or "").strip().lower()
        out.append({"nazev": name, "v_clanku": _text(item.get("v_clanku"), 160),
                    "jednotka": _text(item.get("jednotka"), 30),
                    "mereni": _text(item.get("test"), 200),
                    "lepsi": {"vyšší": "vyssi", "nižší": "nizsi"}.get(better, better)
                    if better in ("vyssi", "nizsi", "vyšší", "nižší") else "",
                    "citace": _text(item.get("citace"), 600)})
        if len(out) >= MAX_MEASURED:
            break
    return out


# --- podklady pro pravidla a poznatky (hranice a poznatky z celého textu článku) ---------------

MAX_THRESHOLDS = 5
MAX_INSIGHTS = 4
OPERATORS = ("<", "<=", ">", ">=")
THRESHOLD_KINDS = ("hodnota", "asymetrie", "zmena")
INSIGHT_KINDS = {"naroky": "naroky", "nároky": "naroky", "trenink": "trenink",
                 "trénink": "trenink"}


def _thresholds(items) -> list[dict]:
    """Hranice pro rozhodnutí, které článek uvádí (krok 1) – jen s číslem a větou z článku."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        op = str(item.get("operator") or "").strip().replace("≤", "<=").replace("≥", ">=")
        try:
            value = float(str(item.get("prah")).replace(",", ".").strip())
        except (TypeError, ValueError):
            continue
        quote = _text(item.get("citace"), 1200)
        if op not in OPERATORS or not quote or value != value:     # NaN
            continue
        kind = _text(item.get("druh"), 20).lower().replace("ě", "e")
        out.append({"velicina": _text(item.get("velicina") or item.get("veličina"), 120),
                    "druh": kind if kind in THRESHOLD_KINDS else "hodnota",
                    "operator": op, "prah": int(value) if value == int(value) else value,
                    "jednotka": _text(item.get("jednotka"), 30),
                    "vyznam": _text(item.get("vyznam") or item.get("význam"), 300),
                    "citace": quote})
        if len(out) >= MAX_THRESHOLDS:
            break
    return out


def _insights(items) -> list[dict]:
    """Poznatky, které článek svými výsledky dokládá (krok 1) – jen s větou z článku."""
    from .insights import MAX_CLIENT, MAX_QUOTE, MAX_STATEMENT

    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        kind = INSIGHT_KINDS.get(_text(item.get("druh"), 20).lower())
        quote = _text(item.get("citace"), MAX_QUOTE)
        statement = _text(item.get("zjisteni") or item.get("zjištění"), MAX_STATEMENT)
        client = _text(item.get("pro_klienta"), MAX_CLIENT)
        if kind is None or not quote or not (statement or client):
            continue
        out.append({"druh": kind, "schopnost": _text(item.get("schopnost"), 120),
                    "zjisteni": statement, "pro_klienta": client, "citace": quote})
        if len(out) >= MAX_INSIGHTS:
            break
    return out


MAX_RELIABILITY = 6
MAX_REFERENCE = 10
PERCENTILES = ("5", "10", "25", "50", "75", "90", "95")
STATISTICS = ("MDC", "SEM", "TE", "ICC", "CV", "SWC", "SD")
BASIS_PARTS = ("prahy", "poznatky", "spolehlivost", "referencni_hodnoty", "zduvodneni")
MAX_JUSTIFICATIONS = 6
# druh zdůvodnění metodiky (Justification.Kind) – i jak ho model napíše jinak
JUSTIFICATION_KINDS = {"proc": "proc", "proč": "proc", "platnost": "proc", "validita": "proc",
                       "postup": "postup", "protokol": "postup", "presnost": "presnost",
                       "přesnost": "presnost", "spolehlivost": "presnost"}


def _number(value):
    try:
        number = float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    if number != number:                                   # NaN
        return None
    return int(number) if number == int(number) else number


def _reliability(items) -> list[dict]:
    """Čísla spolehlivosti měření (krok 1) – statistika, číslo a věta z článku."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        stat = _text(item.get("statistika"), 10).upper().replace("SDC", "MDC")
        value = _number(item.get("hodnota"))
        quote = _text(item.get("citace"), 1200)
        if stat not in STATISTICS or value is None or not quote:
            continue
        out.append({"velicina": _text(item.get("velicina") or item.get("veličina"), 120),
                    "statistika": stat, "hodnota": value,
                    "jednotka": _text(item.get("jednotka"), 30),
                    "populace": _text(item.get("populace"), 300), "citace": quote})
        if len(out) >= MAX_RELIABILITY:
            break
    return out


def _percentiles(value) -> dict:
    """Percentily skupiny {"25": 31.2, …} – jen známé percentily s číslem."""
    out = {}
    for key, number in (value.items() if isinstance(value, dict) else []):
        key = str(key).strip().upper().removeprefix("P")
        number = _number(number)
        if key in PERCENTILES and number is not None:
            out[key] = number
    return out


def _reference_values(items) -> list[dict]:
    """
    Hodnoty skupin sportovců použitelné jako norma (krok 1) – průměr ± SD nebo percentily,
    podmínky skupiny (sport, pohlaví, věk, úroveň, hmotnost, n) a věta nebo řádek tabulky.
    """
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        mean, sd = _number(item.get("prumer")), _number(item.get("sd"))
        percentiles = _percentiles(item.get("percentily"))
        quote = _text(item.get("citace"), 1200)
        if (mean is None and not percentiles) or not quote:
            continue
        sex = str(item.get("pohlavi") or "").strip().upper()[:1]
        source = str(item.get("zdroj") or "").strip().lower()
        out.append({"velicina": _text(item.get("velicina") or item.get("veličina"), 120),
                    "skupina": _text(item.get("skupina"), 300), "prumer": mean,
                    "sd": sd if sd is not None and sd > 0 else None,
                    "percentily": percentiles,
                    "sport": _text(item.get("sport"), 80),
                    "pohlavi": sex if sex in ("M", "F") else "",
                    "vek_od": _whole(item.get("vek_od")), "vek_do": _whole(item.get("vek_do")),
                    "uroven": _text(item.get("uroven") or item.get("úroveň"), 60),
                    "hmotnost_od": _number(item.get("hmotnost_od")),
                    "hmotnost_do": _number(item.get("hmotnost_do")),
                    "n": _whole(item.get("n")),
                    "zdroj": "tabulka" if source.startswith("tab") else "text",
                    "jednotka": _text(item.get("jednotka"), 30), "citace": quote})
        if len(out) >= MAX_REFERENCE:
            break
    return out


def threshold_in(value: float, sentence: str) -> bool:
    """Stojí hranice ve větě? I jako procenta nebo podíl (0,75 a 75 %)."""
    candidates = {round(value, 6), round(value * 100, 6), round(value / 100, 6)}
    return any(not unsupported_numbers(f"{abs(c):g}", sentence) for c in candidates if c)


def _justifications(items) -> list[dict]:
    """Zdůvodnění metodiky testu z článku (krok 1) – druh, tvrzení česky a věta z článku."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        kind = JUSTIFICATION_KINDS.get(str(item.get("druh") or "").strip().lower())
        statement = _text(item.get("tvrzeni") or item.get("tvrzení"), 400)
        quote = _text(item.get("citace"), 1200)
        if not kind or not statement or not quote:
            continue
        out.append({"test": _text(item.get("test"), 160),
                    "velicina": _text(item.get("velicina") or item.get("veličina"), 120),
                    "druh": kind, "tvrzeni": statement, "citace": quote})
        if len(out) >= MAX_JUSTIFICATIONS:
            break
    return out


def _numbers_of(part: str, item: dict) -> list[tuple[str, float]]:
    """Čísla položky, která musí stát v citované větě: (popis, číslo)."""
    if part == "prahy":
        return [("hranice", float(item["prah"]))]
    if part == "spolehlivost":
        return [(item["statistika"], float(item["hodnota"]))]
    if part == "referencni_hodnoty":
        pairs = [("průměr", float(item["prumer"]))] if item.get("prumer") is not None else []
        if item.get("sd") is not None:
            pairs.append(("SD", float(item["sd"])))
        pairs.extend((f"P{key}", float(value))
                     for key, value in (item.get("percentily") or {}).items())
        return pairs
    return []


LABELS = {"prahy": "hranice", "poznatky": "poznatek", "spolehlivost": "spolehlivost",
          "referencni_hodnoty": "referenční hodnota", "zduvodneni": "zdůvodnění metodiky"}


def verify_basis(parts: dict, haystack: str) -> tuple[dict, list]:
    """
    Podklady ověřené proti celému textu článku (``haystack`` už prošel
    pdf_article.norm): věta musí v textu stát (na rozdělení slov a interpunkci
    nezáleží) a čísla položky (hranice, statistika, průměr a SD) v ní.
    Vrací (ponechané po druzích, zahozené s důvodem).
    """
    from .pdf_article import norm

    kept, dropped = {}, []
    for part, items in parts.items():
        kept[part] = []
        for item in items:
            label = (item.get("velicina") or item.get("pro_klienta") or item.get("zjisteni")
                     or item.get("tvrzeni") or item["citace"])[:80]
            if norm(item["citace"]) not in haystack:
                dropped.append({"co": LABELS[part], "text": label,
                                "duvod": "věta v textu článku není"})
                continue
            if part == "zduvodneni" and (extra := unsupported_numbers(item["tvrzeni"],
                                                                      item["citace"])):
                dropped.append({"co": LABELS[part], "text": label,
                                "duvod": f"číslo {extra[0]} ve větě není"})
                continue
            missing = [(name, value) for name, value in _numbers_of(part, item)
                       if not threshold_in(value, item["citace"])]
            if missing:
                name, value = missing[0]
                dropped.append({"co": LABELS[part], "text": label,
                                "duvod": f"{name} {value:g} ve větě není"})
                continue
            kept[part].append(item)
    return kept, dropped


def split_basis(draft: dict) -> tuple[dict, dict]:
    """Výsledek kroku 1 → (návrh do formuláře, podklady k článku)."""
    draft = dict(draft)
    basis = {part: draft.pop(part, []) for part in BASIS_PARTS}
    basis.update({"zahozeno": draft.pop("podklady_zahozeno", []),
                  "model": draft.get("model", ""), "zdroj": draft.get("zdroj", ""),
                  "vytvoreno": draft.get("vytvoreno", "")})
    return draft, basis


def _better_basis(article_pk: int, basis: dict) -> str:
    """
    Podklady z celého textu se nepřepíšou podklady jen z abstraktu (kurátor třeba
    zaškrtl „jen z abstraktu“ kvůli malému kontextu). Vrací popis ponechaných, nebo "".
    """
    current = Article.objects.filter(pk=article_pk).values_list("ai_podklady", flat=True).first()
    if (current and current.get("zdroj") == SOURCE_PDF and basis.get("zdroj") != SOURCE_PDF
            and any(current.get(part) for part in BASIS_PARTS)):
        return current.get("vytvoreno") or "ano"
    return ""


def basis_text(article, part: str) -> str:
    """
    Podklady článku pro model, který navrhuje pravidla (``part="prahy"``), poznatky
    (``part="poznatky"``), MDC a SWC (``part="spolehlivost"``) nebo normy
    (``part="referencni_hodnoty"``): co AI vypsala z textu článku, s doslovnými větami.
    """
    basis = article.ai_podklady or {}
    # podklady mohou přijít i s katalogem z jiné verze – bez věty z článku se nepoužijí
    items = [i for i in (basis.get(part) or []) if isinstance(i, dict) and i.get("citace")]
    if not items:
        return ""
    whole = basis.get("zdroj") == SOURCE_PDF
    origin = "z celého textu článku" if whole else "z abstraktu"
    if part == "prahy":
        lines = [f"HRANICE Z ČLÁNKU (vypsala je AI {origin}; věty jsou z článku doslova):"]
        for t in items:
            unit = f" {t['jednotka']}" if t.get("jednotka") else ""
            kind = "" if t.get("druh", "hodnota") == "hodnota" else f" ({t['druh']})"
            lines.append(f"- {t.get('velicina') or 'veličina'}{kind} {t.get('operator', '')} "
                         f"{t.get('prah', '')}{unit}"
                         + (f" – {t['vyznam']}" if t.get("vyznam") else ""))
            lines.append(f"  Věta: {t['citace']}")
    elif part == "spolehlivost":
        lines = [f"SPOLEHLIVOST MĚŘENÍ Z ČLÁNKU (vypsala ji AI {origin}; věty jsou z článku "
                 "doslova):"]
        for r in items:
            unit = f" {r['jednotka']}" if r.get("jednotka") else ""
            who = f"; populace: {r['populace']}" if r.get("populace") else ""
            lines.append(f"- {r.get('velicina') or 'veličina'}: {r.get('statistika', '')} "
                         f"{r.get('hodnota', '')}{unit}{who}")
            lines.append(f"  Věta: {r['citace']}")
    elif part == "referencni_hodnoty":
        lines = [f"REFERENČNÍ HODNOTY Z ČLÁNKU (vypsala je AI {origin}; věty jsou z článku "
                 "doslova):"]
        for r in items:
            unit = f" {r['jednotka']}" if r.get("jednotka") else ""
            sd = f" ± {r['sd']}" if r.get("sd") is not None else ""
            who = f"; skupina: {r['skupina']}" if r.get("skupina") else ""
            values = []
            if r.get("prumer") is not None:
                values.append(f"průměr {r['prumer']}{sd}{unit}")
            if r.get("percentily"):
                values.append("percentily " + ", ".join(
                    f"P{k} {v}" for k, v in r["percentily"].items()) + unit)
            lines.append(f"- {r.get('velicina') or 'veličina'}: {'; '.join(values)}{who}")
            lines.append(f"  Věta: {r['citace']}")
    else:
        lines = [f"POZNATKY Z ČLÁNKU (vypsala je AI {origin}; věty jsou z článku doslova):"]
        for i in items:
            kind = "co ve sportu rozhoduje" if i.get("druh") == "naroky" else "co funguje v tréninku"
            lines.append(f"- {kind}: {i.get('schopnost') or 'schopnost'} – "
                         f"{i.get('zjisteni') or i.get('pro_klienta')}")
            lines.append(f"  Věta: {i['citace']}")
    return "\n".join(lines)


def basis_quotes(article, part: str) -> list[str]:
    """Doslovné věty z článku u podkladů daného druhu (jen ty se smějí citovat)."""
    items = (article.ai_podklady or {}).get(part) or []
    return [str(i["citace"]) for i in items if isinstance(i, dict) and i.get("citace")]


def nothing_in_basis(article, part: str) -> bool:
    """
    AI při zpracování CELÉHO textu v článku hranici (poznatek) nenašla a PDF v aplikaci
    uložené není – návrh z abstraktu by nic nového nepřinesl.
    """
    basis = article.ai_podklady or {}
    return bool(basis) and basis.get("zdroj") == SOURCE_PDF and not basis.get(part) \
        and not article.pdf


def _biblio(data) -> dict:
    """Údaje článku, které AI vypsala z první strany PDF (ověří je pdf_article.verify_biblio)."""
    data = data if isinstance(data, dict) else {}
    year = _whole(data.get("rok"))
    current = timezone.now().year
    return {"nazev": _text(data.get("nazev") or data.get("název"), 500).rstrip("."),
            "autori": _text(data.get("autori") or data.get("autoři"), 2000),
            "zdroj": _text(data.get("zdroj"), 300),
            "rok": year if year and 1900 <= year <= current + 1 else None,
            "abstrakt": " ".join(str(data.get("abstrakt") or "").split())[:6000]}


def _whole(value):
    try:
        number = int(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 100000 else None


# Články často píší malá čísla slovy („Twelve male players“).
WORDS = {word: i for i, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
              "eighty": 80, "ninety": 90, "hundred": 100})


def unsupported_numbers(draft: str, source: str) -> list[str]:
    """Čísla v návrhu, která v textu článku nejsou (ani číslicemi, ani slovy)."""
    from apps.reports.narrative import NUMBER, _numbers_in

    known = set()
    _numbers_in(source, known)
    known.update(float(WORDS[w]) for w in re.findall(r"[a-z]+", source.lower()) if w in WORDS)
    out = []
    for raw in NUMBER.findall(draft):
        value = round(abs(float(raw.replace("−", "-").replace(",", "."))), 4)
        if value not in known and raw not in out:
            out.append(raw)
    return out


def clear_stalled(article) -> bool:
    """Zpracování, které se nedokončilo (restart aplikace, model neodpověděl)."""
    from apps.reports.ai_models import timeout_for

    if not article.ai_writing:
        return False
    from . import pdf_reader

    # čtení PDF Doclingem (DOCLING_TIMEOUT) se počítá navíc k dotazům na model
    reading = settings.DOCLING_TIMEOUT if pdf_reader.enabled() else 0
    limit = timedelta(seconds=STALL_FACTOR * timeout_for(article.ai_writing_model) + 60
                      + reading)
    if timezone.now() - article.ai_writing_started_at < limit:
        return False
    _store_failure(article.pk, "Zpracování se nedokončilo (aplikace se mezitím restartovala "
                               "nebo model neodpověděl).", article.ai_writing_model)
    article.refresh_from_db()
    return True


# ---------------------------------------------------------------------------
# Návrh → formulář
# ---------------------------------------------------------------------------

# údaje článku od AI (PDF bez DOI): pole formuláře, klíč v návrhu, popisek
BIBLIO = (("title", "nazev", "název"), ("authors", "autori", "autoři"),
          ("journal", "zdroj", "časopis"), ("year", "rok", "rok"),
          ("abstract", "abstrakt", "abstrakt"))


def biblio_initial(draft: dict, article) -> tuple[dict, list[str]]:
    """
    Údaje článku od AI → formulář: jen do prázdných polí (a místo prozatímního
    názvu „Článek z PDF: …“) – co kurátor nebo PubMed vyplnil, AI nepřepíše.
    """
    from .pdf_article import is_placeholder

    initial, filled = {}, []
    for field_name, key, label in BIBLIO:
        value = (draft.get("udaje") or {}).get(key)
        current = getattr(article, field_name, "") if article.pk else ""
        if value in (None, ""):
            continue
        if not current or (field_name == "title" and is_placeholder(current)):
            initial[field_name] = value
            filled.append(label)
    return initial, filled


def initial_from(draft: dict, article, organization) -> tuple[dict, list[str]]:
    """Předvyplnění formuláře návrhem a seznam polí, která návrh vyplnil."""
    from django.db.models import Q

    from apps.subjects.models import Sport

    initial, filled = biblio_initial(draft, article)

    def put(field_name, value, label):
        if value not in (None, ""):
            initial[field_name] = value
            filled.append(label)

    put("key_finding", draft.get("hlavni_zjisteni"), "hlavní zjištění")
    put("limitations", draft.get("omezeni"), "omezení")
    put("evidence_level", draft.get("uroven_dukazu"), "úroveň evidence")
    population = draft.get("populace") or {}
    put("population_sex", population.get("pohlavi"), "pohlaví")
    put("population_age_min", population.get("vek_od"), "věk od")
    put("population_age_max", population.get("vek_do"), "věk do")
    put("population_level", population.get("uroven"), "úroveň")
    put("sample_size", population.get("velikost_vzorku"), "velikost vzorku")
    if sport := population.get("sport"):
        found = (Sport.objects.filter(Q(organization=organization) | Q(organization__isnull=True))
                 .filter(name__iexact=sport).first())
        if found:
            current = [s.pk for s in article.sports.all()] if article.pk else []
            initial["sports"] = sorted({*current, found.pk})
        else:
            initial["population_sport"] = sport
        filled.append("sport")
    return initial, filled


# ---------------------------------------------------------------------------
# Kdy se článek použije: ukazatele, testy a pravidla (krok 5 formuláře)
# ---------------------------------------------------------------------------

TOPICS_PROMPT = """Jsi kurátor knihovny vědeckých článků laboratoře funkční diagnostiky \
na fakultě tělesné výchovy a sportu. Podle článku vybereš, u kterých ukazatelů, testů \
a pravidel laboratoře se má článek použít, a najdeš veličiny ze studie, které \
v katalogu laboratoře chybějí. Jazykový model, který píše zprávy z testování \
sportovců, pak článek dostane u sportovce, kterému se vybraný ukazatel nebo test měřil, \
a cituje ho, když vybrané pravidlo najde nález. Kurátor tvůj výběr zkontroluje.

Dostaneš shrnutí článku, seznam MĚŘENO V ČLÁNKU (veličiny, které studie měřila) \
a katalog laboratoře: ukazatele, testy, pravidla a produkty ve tvaru „kód – název“.

Odpověz POUZE jedním objektem JSON, bez dalšího textu, s klíči "ukazatele", "testy", \
"pravidla" a "nove".
- "ukazatele", "testy" a "pravidla" jsou seznamy objektů {"kod": "…", "proc": "…"}; \
"proc" je jedna krátká věta česky, proč článek k položce patří (co studie měřila, \
zkoumala nebo z čeho vyvozuje závěr). Kódy jen z katalogu.
- "nove" jsou veličiny z MĚŘENO V ČLÁNKU, které v katalogu NEJSOU – ani pod jiným \
názvem nebo v jiném jazyce. Seznam objektů {"mereno": číslo veličiny ze seznamu, \
"test": "kód testu z katalogu, ve kterém by se veličina měřila, nebo \"\"", \
"druh": "kód produktu z katalogu", "podobny": "kód podobného ukazatele \
z katalogu, nebo \"\""}.

Pravidla:
1. Vyber jen položky, se kterými studie opravdu pracuje. Obecná souvislost s tématem \
nestačí – raději méně položek než nepřesné.
2. Ukazatel vyber, když studie měří nebo vyhodnocuje tuto veličinu (např. výšku výskoku \
z CMJ), i když ji článek nazývá jinak nebo anglicky. Test vyber, když studie používá \
tento test nebo jeho obdobu se stejným pohybem a měřením.
3. Pravidlo vyber jen tehdy, když článek přímo podporuje jeho podmínku nebo doporučení \
(např. hranici asymetrie nebo poměru, se kterou pravidlo pracuje).
4. Veličina, která v katalogu je, patří do "ukazatele", ne do "nove".
5. Když nic nesedí, vrať prázdné seznamy.
6. Kódy opiš přesně z katalogu."""

# klíč v odpovědi modelu, pole formuláře, popisek
TOPICS = (("ukazatele", "metrics", "ukazatele"), ("testy", "protocols", "testy"),
          ("pravidla", "rules", "pravidla"))
MAX_NEW = 12


def topics_text(article, draft: dict) -> str:
    """Co dostane krok 2: shrnutí z kroku 1, abstrakt a seznam měřených veličin – ne celý článek."""
    parts = []
    finding = (draft.get("hlavni_zjisteni") or article.key_finding or "").strip()
    if finding:
        parts.append(f"Hlavní zjištění: {finding}")
    abstract = (article.abstract or (draft.get("udaje") or {}).get("abstrakt") or "").strip()
    if abstract:
        parts.append(f"Abstrakt:\n{abstract}")
    lines = []
    for number, item in enumerate(draft.get("mereno") or [], start=1):
        line = f"{number}. {item['nazev']}" + (f" [{item['jednotka']}]" if item["jednotka"] else "")
        if item["v_clanku"]:
            line += f" – v článku „{item['v_clanku']}“"
        if item["mereni"]:
            line += f"; měřeno: {item['mereni']}"
        lines.append(line)
    parts.append("MĚŘENO V ČLÁNKU\n" + ("\n".join(lines) or "(nic)"))
    return "\n\n".join(parts)


def topics_catalog(organization) -> dict:
    """
    Z čeho jde vybírat (stejně jako ve formuláři): aktivní ukazatele a testy
    a pravidla – sdílené z katalogu a vlastní pracoviště – a produkty. Kód →
    záznam a text katalogu pro model (u ukazatele i testy, ve kterých se měří,
    u pravidla podmínka slovy).
    """
    from django.db.models import Q

    from apps.catalog.models import MetricDef, Protocol, TestKind
    from apps.rules.models import Rule
    from apps.rules.steps import describe

    mine = Q(organization__isnull=True)
    if organization is not None:
        mine |= Q(organization=organization)
    own_last = lambda item: item.organization_id is not None  # noqa: E731  (vlastní přepíše sdílený)
    metrics = sorted(MetricDef.objects.filter(mine, is_active=True)
                     .prefetch_related("protocol_metrics__protocol"), key=own_last)
    protocols = sorted(Protocol.objects.filter(mine, is_active=True), key=own_last)
    rules = list(Rule.objects.filter(mine)
                 .exclude(status__in=[Rule.Status.REPLACED, Rule.Status.REJECTED])
                 .order_by("code", "version"))
    kinds = list(TestKind.objects.all())
    catalog = {"metrics": {m.code.lower(): m for m in metrics},
               "protocols": {p.code.lower(): p for p in protocols},
               "rules": {r.code.lower(): r for r in rules},   # nejvyšší verze pravidla
               "kinds": {k.code.lower(): k for k in kinds}}

    by_code = {m.code: m for m in metrics}

    def metric_line(m):
        tests = sorted({pm.protocol.name for pm in m.protocol_metrics.all()
                        if pm.protocol.is_active})
        unit = f" [{m.unit}]" if m.unit and m.unit != "-" else ""
        return f"{m.code} – {m.name}{unit}" + (f" (testy: {', '.join(tests)})" if tests else "")

    def rule_line(r):
        condition = describe(r.condition, by_code) if r.condition else ""
        return (f"{r.code} – {r.name}" + (f": {condition}" if condition else "")
                + ("" if r.is_active else " (vypnuté)"))

    catalog["text"] = (
        "UKAZATELE\n" + "\n".join(metric_line(m) for m in catalog["metrics"].values())
        + "\n\nTESTY\n" + "\n".join(f"{p.code} – {p.name}" + (f" ({p.device})" if p.device else "")
                                    for p in catalog["protocols"].values())
        + "\n\nPRAVIDLA\n" + ("\n".join(rule_line(r) for r in catalog["rules"].values())
                                or "(žádná)")
        + "\n\nPRODUKTY\n" + "\n".join(f"{k.code} – {k.name}" for k in kinds))
    return catalog


def write_topics(article_pk: int, model: str, draft: dict,
                 organization_id: int | None = None) -> dict:
    """Krok 2: porovnání s katalogem z výsledku kroku 1. Chyba → {"chyba", "model"}."""
    from apps.core.models import Organization
    from apps.reports import llm

    article = Article.objects.get(pk=article_pk)
    organization = (Organization.objects.filter(pk=organization_id).first()
                    if organization_id else None)
    catalog = topics_catalog(organization)
    measured = draft.get("mereno") or []
    messages = [
        {"role": "system", "content": TOPICS_PROMPT},
        {"role": "user", "content": f"{_header(article, draft)}\n{topics_text(article, draft)}"
                                    f"\n\nKATALOG LABORATOŘE – vybírej jen odtud\n\n"
                                    f"{catalog['text']}"},
    ]
    try:
        reply, data = _chat(messages, model, lambda t: parse_topics(t, catalog, measured),
                            "Odpověz znovu, POUZE platným objektem JSON s klíči ukazatele, "
                            "testy, pravidla a nove, bez dalšího textu.")
    except (llm.LLMError, DraftError) as exc:
        return {"chyba": str(exc)[:500], "model": model}
    return {**data, "model": reply.model, "zdroj": SOURCE_READING,
            "sekund": round(reply.seconds), "vytvoreno": timezone.now().isoformat()}


def _code(item: dict, *keys) -> str:
    return str(next((item[k] for k in keys if item.get(k)), "") or "").strip().lower()


def parse_topics(text: str, catalog: dict, measured: list | None = None) -> dict:
    """Výběr z odpovědi modelu – jen kódy, které v katalogu jsou; ostatní jmenuje."""
    data = _json_value(text)
    if not isinstance(data, dict) or not any(key in data for key, _, _ in TOPICS):
        raise DraftError("V odpovědi modelu chybí ukazatele, testy i pravidla.")
    out, unknown = {}, []
    for key, field_name, _ in TOPICS:
        items = data.get(key)
        picked, seen = [], set()
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                code = item.get("kod") or item.get("kód") or item.get("code")
                why = item.get("proc") or item.get("proč") or ""
            else:
                code, why = item, ""
            code = str(code or "").strip()
            found = catalog[field_name].get(code.lower())
            if found is None:
                if code and code not in unknown:
                    unknown.append(code)
                continue
            if found.pk in seen:
                continue
            seen.add(found.pk)
            picked.append({"pk": found.pk, "kod": found.code, "nazev": found.name,
                           "proc": " ".join(str(why).split())[:300]})
        out[key] = picked
    out["nezname"] = unknown[:20]
    out["nove"] = _new_metrics(data.get("nove"), catalog, measured or [])
    return out


def _new_metrics(items, catalog: dict, measured: list) -> list[dict]:
    """
    Veličiny z článku, které v katalogu nejsou (krok 2), s testem a produktem,
    do kterého by patřily. Co se v katalogu jmenuje stejně, není nové.
    """
    from apps.catalog.models import TestFamily, TestKind

    from .pdf_article import norm

    known = {norm(m.name) for m in catalog["metrics"].values()}
    known |= {norm(m.code.replace("_", " ")) for m in catalog["metrics"].values()}
    kinds = catalog.get("kinds") or {}
    out, used = [], set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            number = int(str(item.get("mereno") or item.get("měřeno") or "").strip())
        except ValueError:
            continue
        if not 1 <= number <= len(measured) or number in used:
            continue
        quantity = measured[number - 1]
        if norm(quantity["nazev"]) in known or (quantity["v_clanku"]
                                                and norm(quantity["v_clanku"]) in known):
            continue
        used.add(number)
        protocol = catalog["protocols"].get(_code(item, "test"))
        kind = (kinds.get(protocol.family.lower()) if protocol is not None
                else kinds.get(_code(item, "druh")))
        if kind is None:
            kind = kinds.get(TestKind.default_code(TestFamily.OTHER).lower())
        similar = catalog["metrics"].get(_code(item, "podobny", "podobný"))
        out.append({**quantity, "cislo": number,
                    "test": protocol.code if protocol else "",
                    "test_pk": protocol.pk if protocol else None,
                    "test_nazev": protocol.name if protocol else "",
                    "druh": kind.code if kind else "", "druh_nazev": kind.name if kind else "",
                    "podobny": similar.code if similar else "",
                    "podobny_nazev": similar.name if similar else ""})
        if len(out) >= MAX_NEW:
            break
    return out


def topics_initial(topics: dict, article) -> tuple[dict, dict, list[str]]:
    """
    Návrh témat → zaškrtnutí ve formuláři: k tomu, co už je vybrané (nic se
    neodškrtne). Vrátí počáteční hodnoty, navržené položky po polích
    ({pk: proč} – pro značku AI) a popis, co návrh vyplnil.
    """
    current = {
        "metrics": set(article.metrics.values_list("pk", flat=True)),
        "protocols": set(article.protocols.values_list("pk", flat=True)),
        "rules": set(article.rule_articles.values_list("rule_id", flat=True)),
    }
    initial, suggested, filled = {}, {}, []
    for key, field_name, label in TOPICS:
        items = topics.get(key) or []
        suggested[field_name] = {item["pk"]: item.get("proc") or "navrženo AI" for item in items}
        if items:
            initial[field_name] = sorted(current[field_name] | set(suggested[field_name]))
            filled.append(f"{label} {len(items)}")
    return initial, suggested, filled
