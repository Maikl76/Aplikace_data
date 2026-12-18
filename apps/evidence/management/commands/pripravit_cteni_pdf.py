"""
Připraví čtení PDF článků Doclingem na tomto počítači (docs/clanky.md, část Čtení PDF).

Stáhne modely Doclingu (rozvržení stránky, tabulky, OCR – stovky MB) do ``DOCLING_DIR``
(výchozí ``docling-modely/`` vedle aplikace, není v gitu; ne „docling/“ – složka by
zastínila knihovnu stejného jména) a vyzkouší čtení bez internetu: PDF
přečte jednoduše (pypdf) i Doclingem a vypíše, kolik tabulek Docling našel, jak dlouho
četl a začátek první tabulky. Zkouší se na PDF ze ``--soubor``, jinak na prvním uloženém
PDF v knihovně článků, jinak na malém ukázkovém PDF s tabulkou (vytvoří si ho sám).

    python manage.py pripravit_cteni_pdf              stáhnout, co chybí, a vyzkoušet
    python manage.py pripravit_cteni_pdf --zapnout    po úspěšné zkoušce zapnout v .env
    python manage.py pripravit_cteni_pdf --jen-zkouska --soubor C:\\clanky\\clanek.pdf

Knihovny instaluje ``zapnout-cteni-pdf.bat`` (python -m pip install -r requirements/docling.txt).
PDF se čte v tomto počítači; internet je potřeba jen jednou, na stažení modelů.
"""

import io
import os
import re
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core import envfile
from apps.evidence import ai_draft, pdf_reader

INSTALL = "python -m pip install -r requirements/docling.txt"
MARKER = ".stazeno"      # modely jsou stažené celé (bez něj se stahuje znovu)
PREVIEW_LINES = 6


class Command(BaseCommand):
    help = ("Stáhne modely Doclingu pro čtení PDF článků (tabulky, sken), vyzkouší je "
            "a případně čtení zapne v .env.")

    def add_arguments(self, parser):
        parser.add_argument("--zapnout", action="store_true",
                            help="po úspěšné zkoušce zapsat do .env PDF_READER=docling")
        parser.add_argument("--jen-zkouska", action="store_true", help="nic nestahovat")
        parser.add_argument("--bez-zkousky", action="store_true", help="jen stáhnout")
        parser.add_argument("--soubor", default="", help="PDF, na kterém čtení vyzkoušet")

    def handle(self, *args, **options):
        self._library()
        if not options["jen_zkouska"]:
            self._download(Path(settings.DOCLING_DIR))
        if not options["bez_zkousky"]:
            self._trial(options["soubor"])
        if options["zapnout"]:
            self._enable(envfile.path())

    # --- knihovna a modely -------------------------------------------------------------

    def _library(self):
        if not pdf_reader.installed():
            raise CommandError(f"Knihovna Docling není nainstalovaná. Nainstalujte ji: {INSTALL} "
                               "(nebo spusťte zapnout-cteni-pdf.bat).")
        try:
            import docling.document_converter  # noqa: F401
        except Exception as exc:  # noqa: BLE001 – ImportError, chybějící DLL…
            raise CommandError(
                f"Knihovnu Docling se nepodařilo načíst ({exc}). Na Windows k ní bývá potřeba "
                "„Microsoft Visual C++ Redistributable“ (x64) – nainstalujte ji a příkaz "
                "spusťte znovu.") from exc

    def _download(self, target: Path):
        if (target / MARKER).exists():
            self.stdout.write(f"Modely Doclingu už jsou stažené ({target}).")
            return
        from docling.utils.model_downloader import download_models

        self.stdout.write(f"Stahuji modely Doclingu do {target} (stovky MB, poprvé i několik "
                          "minut)…")
        try:
            download_models(output_dir=target, progress=True, with_layout=True,
                            with_tableformer=True, with_rapidocr=True,
                            with_form_field_classifier=False, with_code_formula=False,
                            with_picture_classifier=False)
        except Exception as exc:  # noqa: BLE001 – síť, disk, Hugging Face
            raise CommandError(f"Modely se nepodařilo stáhnout ({exc}). Je počítač připojený "
                               "k internetu? Příkaz spusťte znovu – co už je stažené, "
                               "zůstane.") from exc
        (target / MARKER).write_text("modely Doclingu pro čtení PDF článků\n", encoding="utf-8")
        self.stdout.write(self.style.SUCCESS("Modely stažené."))

    # --- zkouška -----------------------------------------------------------------------

    def _trial(self, path: str):
        name, data = self._sample(path)
        self.stdout.write(f"Zkouším čtení: {name}")
        # čte se bez internetu – jen ze stažených modelů (tak jako v provozu)
        offline = os.environ.get("HF_HUB_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            self._read(data)
        finally:
            if offline is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = offline

    def _read(self, data: bytes):
        started = time.monotonic()
        try:
            plain = ai_draft.read_pdf(io.BytesIO(data)).text
        except ai_draft.DraftError:
            plain = ""
        simple = time.monotonic() - started
        scan = len(plain) <= ai_draft.MIN_PDF_TEXT
        started = time.monotonic()
        try:
            markdown, tables, pages, partial = pdf_reader._docling(io.BytesIO(data), ocr=scan)
        except Exception as exc:  # noqa: BLE001
            hint = ("" if (Path(settings.DOCLING_DIR) / MARKER).exists() else
                    " Modely asi nejsou stažené – spusťte příkaz bez --jen-zkouska.")
            raise CommandError(f"Docling PDF nepřečetl: {exc}.{hint} Čtení zůstává "
                               "jednoduché (pypdf).") from exc
        seconds = time.monotonic() - started
        text = ai_draft.clean_text(markdown)
        self.stdout.write(f"  jednoduše (pypdf): {len(plain)} znaků za {simple:.1f} s"
                          + (" – sken bez textové vrstvy" if scan else ""))
        self.stdout.write(f"  Docling: {len(text)} znaků, stran {pages}, tabulek {tables}, "
                          f"za {seconds:.1f} s" + (" – OCR" if scan else "")
                          + (" – nedočteno (časový limit)" if partial else ""))
        if preview := _first_table(markdown):
            self.stdout.write("  první tabulka:")
            for line in preview:
                self.stdout.write(f"    {line}")
        elif not tables:
            self.stdout.write("  Tabulku Docling v tomto PDF nenašel – vyzkoušejte článek "
                              "s tabulkou: --soubor cesta\\k\\clanku.pdf")
        self.stdout.write(self.style.SUCCESS("Docling čte PDF v tomto počítači i bez internetu."))

    def _sample(self, path: str) -> tuple[str, bytes]:
        """PDF na zkoušku: zadaný soubor → první uložené PDF v knihovně → ukázkové."""
        from apps.evidence.models import Article

        if path:
            file = Path(path)
            if not file.is_file():
                raise CommandError(f"Soubor {path} neexistuje.")
            return file.name, file.read_bytes()
        for article in Article.objects.exclude(pdf="").order_by("-pk")[:5]:
            try:
                with article.pdf.open("rb") as handle:
                    return f"uložené PDF článku „{article.title[:60]}“", handle.read()
            except (OSError, ValueError):
                continue                       # soubor zmizel z disku – zkusí další
        return "ukázkové PDF s tabulkou (vytvořené pro zkoušku)", sample_pdf()

    # --- zapnutí -----------------------------------------------------------------------

    def _enable(self, env_file: Path):
        line = f"PDF_READER={pdf_reader.DOCLING}"
        if not env_file.exists():
            self.stdout.write(f"Soubor .env neexistuje – čtení zapněte ručně ({line}).")
            return
        text = env_file.read_text(encoding="utf-8")
        match = re.search(r"^PDF_READER=(.*)$", text, flags=re.MULTILINE)
        current = match.group(1).strip().strip("\"'").lower() if match else ""
        if current == pdf_reader.DOCLING:
            self.stdout.write("Čtení PDF Doclingem už je v .env zapnuté.")
            return
        if match:
            text = text[:match.start()] + line + text[match.end():]
        else:
            text = text.rstrip("\n") + ("\n\n# Čtení PDF článků: docling (tabulky zachová, "
                                        "sken přečte) | pypdf (jednoduché).\n") + line + "\n"
        env_file.write_text(text, encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"Do .env zapsáno: {line}. Platí po novém "
                                             "spuštění aplikace."))


def _first_table(markdown: str) -> list[str]:
    """Prvních pár řádků první tabulky v markdownu (řádky začínající „|“)."""
    lines, found = [], False
    for row in markdown.splitlines():
        if row.lstrip().startswith("|"):
            found = True
            lines.append(row.strip()[:110])
            if len(lines) >= PREVIEW_LINES:
                break
        elif found:
            break
    return lines


# --- ukázkové PDF ----------------------------------------------------------------------
# Smyšlený krátký „článek“ s tabulkou jako ve vědeckých časopisech (čáry nad a pod
# záhlavím a na konci). Jen na zkoušku čtení – žádná skutečná data.

SAMPLE_TEXT = [
    "Countermovement jump in junior tennis players: a methods example",
    "Methods. Twenty junior players performed three countermovement jumps on dual force",
    "plates. Jump height was calculated from take-off velocity. The best trial was used.",
    "Participants rested for two minutes between trials and wore their own shoes.",
    "Results. Mean values by sex are given in Table 1. Values are mean and SD.",
    "Boys jumped higher than girls; the difference was similar for peak power.",
]
SAMPLE_TABLE = [
    ("Variable", "Boys (n = 10)", "Girls (n = 10)"),
    ("Jump height (cm)", "34.2 (4.1)", "27.5 (3.6)"),
    ("Peak power (W/kg)", "52.8 (5.9)", "44.1 (5.2)"),
    ("RSI modified", "0.48 (0.07)", "0.39 (0.06)"),
]


def sample_pdf() -> bytes:
    """Jednostránkové PDF se smyšleným textem a tabulkou (Helvetica, bez dalších souborů)."""
    ops = ["BT /F1 13 Tf 56 770 Td (" + _escape(SAMPLE_TEXT[0]) + ") Tj ET"]
    y = 740
    for line in SAMPLE_TEXT[1:]:
        ops.append(f"BT /F1 10 Tf 56 {y} Td ({_escape(line)}) Tj ET")
        y -= 15
    ops.append(f"BT /F1 10 Tf 56 {y - 10} Td (Table 1. Countermovement jump by sex.) Tj ET")
    top = y - 22
    columns = (56, 250, 400)
    ops.append(f"0.6 w 56 {top} m 540 {top} l S")
    row_y = top - 14
    for index, row in enumerate(SAMPLE_TABLE):
        for x, cell in zip(columns, row, strict=True):
            ops.append(f"BT /F1 10 Tf {x} {row_y} Td ({_escape(cell)}) Tj ET")
        if index == 0:
            ops.append(f"0.4 w 56 {row_y - 6} m 540 {row_y - 6} l S")
        row_y -= 18
    ops.append(f"0.6 w 56 {row_y + 8} m 540 {row_y + 8} l S")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream
        + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
