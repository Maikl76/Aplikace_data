"""
Čtení PDF článku pro AI – docs/clanky.md, část „Čtení PDF“.

AI čte celý text článku a aplikace proti němu kontroluje doslovné věty (hranice,
normy, spolehlivost, poznatky). Text z PDF jde získat dvojím způsobem:

- **pypdf** (výchozí, vždy po ruce): rychle přečte textovou vrstvu PDF. Tabulku ale
  rozsype do řady čísel – AI pak odhaduje, které číslo patří do kterého sloupce – a
  naskenované PDF (bez textové vrstvy) nepřečte vůbec.
- **Docling** (IBM, licence MIT; ``PDF_READER=docling``): rozpozná rozvržení stránky
  a tabulky. Tabulka zůstane tabulkou (v textu pro AI jako tabulka v markdownu, řádek
  po řádku) a sken se přečte pomocí OCR. Je pomalejší (desítky sekund na článek),
  proto čte jen na pozadí při zpracování článku AI a přečtený text se u článku uloží
  (``Article.pdf_text``, ``Article.pdf_cteni``). AI i pozdější kontrola vět pak čtou
  totéž a pomalé čtení proběhne jednou na PDF. Uložený text patří k PDF se stejným
  otiskem – nové PDF se čte znovu.

Docling není v základní instalaci (knihovny strojového učení, stovky MB). PDF čte počítač,
na kterém aplikace běží – na serveru ho zapne balíček ``vytvorit-balicek-cteni-pdf.bat`` →
``zapnout-cteni-pdf.bat`` ve složce serveru (server/sprava.py, docs/server.md), na
laboratorním počítači ``zapnout-cteni-pdf.bat``; ``manage.py pripravit_cteni_pdf`` stáhne
modely do ``DOCLING_DIR``, vyzkouší je a čtení zapne. Když Docling zapnutý není, chybí nebo
selže, čte se jako dřív pypdf – kvůli Doclingu aplikace nikdy nepřestane fungovat.
"""

import hashlib
import io
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DOCLING = "docling"
PYPDF = "pypdf"
FIRST_CHARS = 6000       # začátek textu ≈ první strany (název, autoři, abstrakt) – u skenu
SHARE = 0.5              # Docling přečetl míň než polovinu textu pypdf → spíš chyba rozvržení
_LOCK = threading.Lock()  # jeden Docling najednou: je náročný na procesor i paměť


@dataclass
class Reading:
    """Přečtený text PDF a jak se četl."""

    text: str
    reader: str = PYPDF
    tables: int = 0           # kolik tabulek Docling rozpoznal
    pages: int = 0
    ocr: bool = False         # text ze skenu (OCR)
    seconds: float = 0.0
    note: str = ""            # proč se nečetlo Doclingem, ač je zapnutý
    first: str = ""           # začátek textu (první strany) – údaje článku u skenu

    def info(self, fingerprint: str) -> dict:
        """Záznam do Article.pdf_cteni."""
        return {"cteni": self.reader, "otisk": fingerprint, "tabulek": self.tables,
                "stran": self.pages, "ocr": self.ocr, "sekund": round(self.seconds),
                "poznamka": self.note[:300],
                "kdy": timezone.now().isoformat(timespec="seconds")}


def installed() -> bool:
    """Je knihovna Docling nainstalovaná? (Nenačítá ji – to trvá.)"""
    from importlib.util import find_spec

    try:
        return find_spec("docling") is not None
    except (ImportError, ValueError):
        return False


def enabled() -> bool:
    """Číst Doclingem? Zapnuté v nastavení (PDF_READER=docling) a knihovna je nainstalovaná."""
    return settings.PDF_READER == DOCLING and installed()


def fingerprint(file) -> str:
    """Otisk obsahu PDF – přečtený text platí jen pro PDF se stejným otiskem."""
    digest = hashlib.sha256()
    file.seek(0)
    for chunk in iter(lambda: file.read(1 << 20), b""):
        digest.update(chunk)
    file.seek(0)
    return digest.hexdigest()[:32]


def stored(article, file=None) -> dict | None:
    """
    Uložené čtení PDF článku (Article.pdf_cteni), když patří k jeho uloženému PDF;
    jinak None. ``file`` = už otevřené uložené PDF (ušetří druhé otevření).
    """
    info = article.pdf_cteni or {}
    if not (article.pdf and article.pdf_text and info.get("otisk")):
        return None
    if file is None:
        try:
            article.pdf.open("rb")
        except (OSError, ValueError):
            return None              # soubor zmizel z disku – číst není co
        try:
            current = fingerprint(article.pdf)
        finally:
            article.pdf.close()
    else:
        current = fingerprint(file)
    return info if current == info["otisk"] else None


def pending(article) -> bool:
    """Má zpracování přečíst uložené PDF Doclingem? (Zapnutý a ještě ho tak nečetl.)"""
    if not article.pdf or not enabled():
        return False
    info = stored(article)
    return info is None or info.get("cteni") != DOCLING


def read(file, *, plain: str | None = None) -> Reading:
    """
    Celý text PDF pro AI: Docling, když je zapnutý a zvládne to; jinak pypdf.
    ``plain`` = text, který už přečetl pypdf (druhé čtení se ušetří).
    """
    from .ai_draft import MIN_PDF_TEXT, DraftError, clean_text, read_pdf

    if plain is None:
        try:
            plain = read_pdf(file).text
        except DraftError:
            plain = ""               # poškozené PDF – Docling ho možná přečte
    if not enabled():
        return Reading(text=plain)
    scan = len(plain) <= MIN_PDF_TEXT
    started = time.monotonic()
    try:
        markdown, tables, pages, partial = _docling(file, ocr=scan)
    except Exception as exc:  # noqa: BLE001 – cokoli z knihoven strojového učení
        logger.exception("Docling PDF nepřečetl")
        return Reading(text=plain, seconds=time.monotonic() - started,
                       note=f"Docling PDF nepřečetl ({_short(exc)}) – přečteno jednoduše.")
    seconds = time.monotonic() - started
    text = clean_text(markdown)
    if not scan and partial:
        return Reading(text=plain, seconds=seconds,
                       note="Docling nedočetl PDF v časovém limitu – přečteno jednoduše.")
    if not scan and len(text) < SHARE * len(plain):
        return Reading(text=plain, seconds=seconds,
                       note="Docling přečetl výrazně méně textu než jednoduché čtení – "
                            "použito jednoduché.")
    return Reading(text=text, reader=DOCLING, tables=tables, pages=pages, ocr=scan,
                   seconds=seconds, first=markdown[:FIRST_CHARS],
                   note="Sken nedočten celý (časový limit)." if partial else "")


def read_article(article) -> Reading:
    """Přečte uložené PDF článku (na pozadí) a text i způsob čtení u článku uloží."""
    from .models import Article

    article.pdf.open("rb")
    try:
        mark = fingerprint(article.pdf)
        reading = read(article.pdf)
    finally:
        article.pdf.close()
    Article.objects.filter(pk=article.pk).update(pdf_text=reading.text,
                                                 pdf_cteni=reading.info(mark))
    return reading


def _docling(file, *, ocr: bool) -> tuple[str, int, int, bool]:
    """(markdown, tabulek, stran, nedočteno). Modely z DOCLING_DIR, když jsou stažené."""
    from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=ocr, do_table_structure=True,
                                 document_timeout=float(settings.DOCLING_TIMEOUT))
    options.table_structure_options.do_cell_matching = True
    models = Path(settings.DOCLING_DIR)
    if models.is_dir() and any(models.iterdir()):
        options.artifacts_path = models      # stažené předem – čte se bez internetu
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    file.seek(0)
    data = file.read()
    file.seek(0)
    with _LOCK:
        result = converter.convert(DocumentStream(name="clanek.pdf", stream=io.BytesIO(data)))
    if result.status not in (ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS):
        raise RuntimeError(f"převod skončil stavem {result.status}")
    document = result.document
    # bez escapování: „p < 0,05“ musí zůstat, jak v článku stojí (kontrola doslovných vět)
    markdown = document.export_to_markdown(escape_underscores=False, escape_html=False,
                                           image_placeholder="")
    return (markdown, len(document.tables), document.num_pages(),
            result.status == ConversionStatus.PARTIAL_SUCCESS)


def _short(exc: Exception) -> str:
    text = " ".join(str(exc).split()) or type(exc).__name__
    return text[:160]


def label(info: dict | None) -> str:
    """Jak se PDF četlo – jedna věta pro stránku článku."""
    if not info:
        return ""
    if info.get("cteni") == DOCLING:
        parts = ["sken přečten pomocí OCR" if info.get("ocr") else "tabulky zachované"]
        if info.get("tabulek"):
            parts.append(f"tabulek {info['tabulek']}")
        if info.get("stran"):
            parts.append(f"stran {info['stran']}")
        text = "Docling – " + ", ".join(parts)
    else:
        text = "jednoduše (pypdf) – tabulky mohou být rozházené"
    if info.get("poznamka"):
        text += f". {info['poznamka']}"
    return text
