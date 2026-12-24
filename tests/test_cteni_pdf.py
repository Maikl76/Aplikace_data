"""
Čtení PDF článku Doclingem (docs/clanky.md, Čtení PDF): tabulky zůstanou tabulkami, sken
se přečte (OCR), přečtený text se u článku uloží a AI i kontrola vět čtou totéž. Bez
Doclingu (nebo když selže) se čte jako dřív pypdf. Docling tu nahrazuje náhrada se
stejným rozhraním – skutečná knihovna a její modely v testech nejsou.
"""

import io
import json
import sys
import types
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.evidence import ai_draft, pdf_reader
from apps.evidence.management.commands import pripravit_cteni_pdf as command
from apps.evidence.models import Article
from apps.rules import ai as rules_ai
from tests.test_clanky_ai import NIC, ODPOVED, TEXT, _admin, _form, make_pdf, media  # noqa: F401
from tests.test_clanky_pdf import TITLE_B, UDAJE_B, lines_b, pubmed, upload  # noqa: F401
from tests.test_llm import mereni, model  # noqa: F401  (fixtury)

ROW = "| Jump height (cm) | 34.2 (4.1) | 27.5 (3.6) |"
TABLE = "| Variable | Boys (n = 10) | Girls (n = 10) |\n|---|---|---|\n" + ROW
MARKDOWN = ("## Isometric strength and serve velocity\n\n" + "\n\n".join(TEXT)
            + "\n\nTable 1. Countermovement jump by sex (p < 0.05).\n\n" + TABLE
            + "\n\n## 5. References\n\nSmith J 2001")
REFERENCE = {"velicina": "Výška výskoku", "skupina": "chlapci", "prumer": 34.2, "sd": 4.1,
             "percentily": {}, "zdroj": "tabulka", "jednotka": "cm", "citace": ROW}


class FakeDocling:
    """Náhrada knihovny Docling: vrátí připravený markdown a pamatuje si, jak se volala."""

    def __init__(self, markdown=MARKDOWN, tables=1, pages=3):
        self.markdown, self.tables, self.pages = markdown, tables, pages
        self.status, self.fail = "success", None
        self.calls, self.downloads, self.export = [], [], {}

    def install(self, monkeypatch):
        fake = self

        class ConversionStatus:
            SUCCESS, PARTIAL_SUCCESS, FAILURE = "success", "partial_success", "failure"

        class InputFormat:
            PDF = "pdf"

        class DocumentStream:
            def __init__(self, name, stream):
                self.name, self.stream = name, stream

        class TableOptions:
            do_cell_matching = False

        class PdfPipelineOptions:
            def __init__(self, do_ocr=True, do_table_structure=True, document_timeout=None):
                self.do_ocr, self.do_table_structure = do_ocr, do_table_structure
                self.document_timeout, self.artifacts_path = document_timeout, None
                self.table_structure_options = TableOptions()

        class PdfFormatOption:
            def __init__(self, pipeline_options):
                self.pipeline_options = pipeline_options

        class Document:
            tables = [object()] * self.tables

            def export_to_markdown(self, **kwargs):
                fake.export = kwargs
                return fake.markdown

            def num_pages(self):
                return fake.pages

        class Result:
            status, document = None, Document()

        class DocumentConverter:
            def __init__(self, format_options):
                self.options = format_options[InputFormat.PDF].pipeline_options

            def convert(self, source):
                options = self.options
                fake.calls.append({"ocr": options.do_ocr, "tabulky": options.do_table_structure,
                                   "bunky": options.table_structure_options.do_cell_matching,
                                   "modely": options.artifacts_path,
                                   "pdf": source.stream.getvalue()[:5]})
                if fake.fail:
                    raise fake.fail
                result = Result()
                result.status = fake.status
                return result

        def download_models(output_dir, **kwargs):
            fake.downloads.append(kwargs)
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "layout").mkdir(exist_ok=True)

        modules = {
            "docling": types.ModuleType("docling"),
            "docling.datamodel": types.ModuleType("docling.datamodel"),
            "docling.datamodel.base_models": types.SimpleNamespace(
                ConversionStatus=ConversionStatus, InputFormat=InputFormat,
                DocumentStream=DocumentStream),
            "docling.datamodel.pipeline_options": types.SimpleNamespace(
                PdfPipelineOptions=PdfPipelineOptions),
            "docling.document_converter": types.SimpleNamespace(
                DocumentConverter=DocumentConverter, PdfFormatOption=PdfFormatOption),
            "docling.utils": types.ModuleType("docling.utils"),
            "docling.utils.model_downloader": types.SimpleNamespace(
                download_models=download_models),
        }
        for name, module in modules.items():
            monkeypatch.setitem(sys.modules, name, module)
        monkeypatch.setattr(pdf_reader, "installed", lambda: True)
        return self


@pytest.fixture
def docling(monkeypatch, settings, tmp_path):
    settings.PDF_READER = "docling"
    settings.DOCLING_DIR = str(tmp_path / "docling-modely")
    (tmp_path / "docling-modely" / "layout").mkdir(parents=True)
    return FakeDocling().install(monkeypatch)


def _reply(**extra):
    return json.dumps({**ODPOVED, "mereno": [], "referencni_hodnoty": [REFERENCE], **extra},
                      ensure_ascii=False)


def _article():
    return Article.objects.create(title="Isometric strength and serve velocity",
                                  authors="Baiget E", journal="J Sports Sci", year=2016,
                                  status=Article.Status.APPROVED)


def _pdf(lines=None, name="clanek.pdf"):
    return SimpleUploadedFile(name, make_pdf(lines or TEXT), content_type="application/pdf")


def test_tabulka_z_doclingu_ai_i_kontrola_vet_ctou_totez(mereni, model, media, docling,  # noqa: F811
                                                         settings):
    _, session = mereni
    admin = _admin(session)
    article = _article()
    model.replies = [_reply(), NIC]
    response = admin.post(f"/clanky/{article.pk}/", _form(
        article, akce="ai", pdf_soubor=_pdf(), ulozit_pdf="1"), follow=True)
    assert "Aplikace nejdřív přečte PDF i s tabulkami (Docling)" in response.content.decode()

    # Docling četl uložené PDF jednou: tabulky, bez OCR (PDF má text), modely ze složky
    assert len(docling.calls) == 1
    call = docling.calls[0]
    assert call["pdf"] == b"%PDF-" and not call["ocr"] and call["tabulky"] and call["bunky"]
    assert str(call["modely"]) == settings.DOCLING_DIR
    assert docling.export == {"escape_underscores": False, "escape_html": False,
                              "image_placeholder": ""}
    # AI dostala tabulku po řádcích, bez seznamu literatury
    system, user = (m["content"] for m in model.requests[0]["body"]["messages"])
    assert ROW in user and "p < 0.05" in user and "Smith J 2001" not in user
    assert "svislými čarami" in system

    article.refresh_from_db()
    assert ROW in article.pdf_text and "References" not in article.pdf_text
    info = article.pdf_cteni
    assert info["cteni"] == "docling" and info["tabulek"] == 1 and info["stran"] == 3
    assert info["otisk"] and not info["ocr"] and not article.ai_writing
    # řádek tabulky jako citace prošel kontrolou – v textu pypdf by nestál
    assert article.ai_podklady["referencni_hodnoty"][0]["prumer"] == 34.2
    assert "Jump height" not in ai_draft.read_pdf(article.pdf.open("rb")).text
    article.pdf.close()
    # pozdější kontrola vět (pravidla, poznatky, zdůvodnění) čte uložený text
    text, _ = rules_ai.article_text(article, full=True)
    assert rules_ai._quote_in(ROW, text)

    page = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "Přečteno: Docling – tabulky zachované, tabulek 1, stran 3" in page
    assert "data-docling-zapnuty" in page

    # znovu zpracovat bez nového PDF: Docling už nečte, AI dostane uložený text
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai"))
    assert len(docling.calls) == 1 and ROW in model.requests[2]["body"]["messages"][1]["content"]


def test_jine_pdf_se_cte_znovu_a_bez_doclingu_jako_drive(mereni, model, media, docling,  # noqa: F811
                                                         settings):
    _, session = mereni
    admin = _admin(session)
    article = _article()
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", pdf_soubor=_pdf(),
                                               ulozit_pdf="1"))
    article.refresh_from_db()
    first_mark = article.pdf_cteni["otisk"]
    assert not pdf_reader.pending(article)

    # nové PDF: uložený text k němu nepatří → čte se znovu
    other = _pdf(TEXT + ["Second edition of the methods section."], "nove.pdf")
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", pdf_soubor=other,
                                               ulozit_pdf="1"))
    article.refresh_from_db()
    assert len(docling.calls) == 2 and article.pdf_cteni["otisk"] != first_mark

    # nahrané PDF, které se neukládá: čte se nahrané (pypdf), uložené se Doclingem nečte –
    # ani když uložené PDF Docling ještě nečetl
    reading = {"pdf_text": article.pdf_text, "pdf_cteni": article.pdf_cteni}
    Article.objects.filter(pk=article.pk).update(pdf_text="", pdf_cteni=None)
    article.refresh_from_db()
    assert pdf_reader.pending(article)
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai",
                                               pdf_soubor=_pdf(["Unsaved upload."] * 40)))
    assert len(docling.calls) == 2
    assert "Unsaved upload." in model.requests[-2]["body"]["messages"][1]["content"]
    Article.objects.filter(pk=article.pk).update(**reading)
    article.refresh_from_db()

    # Docling vypnutý: nic se nečte znovu, uložený text k tomuto PDF platí dál
    settings.PDF_READER = "pypdf"
    assert not pdf_reader.enabled() and not pdf_reader.pending(article)
    content = ai_draft.pdf_source(article)
    assert ROW in content.text

    # článek bez uloženého čtení a bez Doclingu: jako dřív, nic se neukládá
    plain = _article()
    plain.title = "Jiný článek"
    plain.save()
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{plain.pk}/", _form(plain, akce="ai", pdf_soubor=_pdf(),
                                             ulozit_pdf="1"))
    plain.refresh_from_db()
    assert len(docling.calls) == 2 and plain.pdf_text == "" and plain.pdf_cteni is None
    assert "internal rotation" in model.requests[-2]["body"]["messages"][1]["content"]
    assert "Přečteno:" not in admin.get(f"/clanky/{plain.pk}/").content.decode()


def test_docling_selze_nebo_cte_malo_cte_se_jednoduse(mereni, model, media, docling):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = _article()
    docling.fail = RuntimeError("chybí model rozvržení")
    model.replies = [_reply(), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", pdf_soubor=_pdf(),
                                               ulozit_pdf="1"))
    article.refresh_from_db()
    # zpracování doběhlo s textem pypdf; řádek tabulky v něm není → hodnota se zahodí
    assert article.ai_draft_ready and not article.ai_writing
    assert "internal rotation" in model.requests[0]["body"]["messages"][1]["content"]
    assert article.ai_podklady["referencni_hodnoty"] == []
    info = article.pdf_cteni
    assert info["cteni"] == "pypdf" and "chybí model rozvržení" in info["poznamka"]
    page = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "Přečteno: jednoduše (pypdf)" in page and "Docling PDF nepřečetl" in page
    assert pdf_reader.pending(article)                 # příště to Docling zkusí znovu

    # Docling přečte výrazně méně textu (chyba rozvržení) → platí pypdf
    docling.fail, docling.markdown = None, "## Title only"
    article.pdf.open("rb")
    reading = pdf_reader.read(article.pdf)
    article.pdf.close()
    assert reading.reader == "pypdf" and "výrazně méně textu" in reading.note
    # nedočteno v časovém limitu → platí pypdf (u textového PDF)
    docling.markdown, docling.status = MARKDOWN, "partial_success"
    reading = pdf_reader.read(io.BytesIO(make_pdf(TEXT)))
    assert reading.reader == "pypdf" and "časovém limitu" in reading.note


def test_sken_precte_docling_pomoci_ocr(mereni, model, media, docling, pubmed,  # noqa: F811
                                        settings):
    _, session = mereni
    admin = _admin(session)
    docling.markdown = "\n\n".join(lines_b())          # sken: text jen z OCR
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": UDAJE_B}), NIC]
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload([], "sken.pdf"),
                                             "ulozit_pdf": "1"}, follow=True)
    article = Article.objects.get()
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    assert docling.calls[0]["ocr"] is True
    assert article.pdf_cteni["ocr"] is True and article.pdf_cteni["cteni"] == "docling"
    # údaje článku vypsala AI ze začátku textu, který přečetl Docling
    system, user = (m["content"] for m in model.requests[0]["body"]["messages"])
    assert '"udaje"' in system and "Jana Mala, Tomas Velky" in user
    assert article.ai_draft["udaje"]["nazev"] == TITLE_B
    # jak se PDF četlo, řeknou Podrobnosti článku
    page = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "Docling – sken přečten pomocí OCR" in page

    # sken bez uložení PDF Docling nečte – aplikace řekne proč
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload([], "sken2.pdf")},
                          follow=True)
    html = response.content.decode()
    assert "asi je to sken" in html and "Sken přečte Docling, když PDF uložíte" in html
    # bez Doclingu jako dřív
    settings.PDF_READER = "pypdf"
    html = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload([], "sken3.pdf"),
                                         "ulozit_pdf": "1"}, follow=True).content.decode()
    assert "asi je to sken" in html and "Sken přečte Docling" not in html
    assert Article.objects.count() == 1 and len(docling.calls) == 1


def test_sken_bez_textu_i_po_ocr_rekne_proc(mereni, model, media, docling):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = _article()
    docling.markdown = ""
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai",
                                               pdf_soubor=_pdf([" "]), ulozit_pdf="1"))
    article.refresh_from_db()
    assert not model.requests and not article.ai_writing
    assert "ani pomocí OCR" in article.ai_draft["chyba"]


def test_cisteni_textu_v_markdownu():
    text = ai_draft.clean_text(
        "## Results\n\n" + "Long result sentence. " * 40 + "\n\n" + TABLE
        + "\n\n**Funding:** Grant 123.\n\n## 7. References\n\nSmith J 2001")
    assert ROW in text and "Grant 123" not in text and "Smith J 2001" not in text
    # pypdf text se čistí jako dřív
    plain = ai_draft.clean_text("Intro\n" + "Text. " * 200 + "\nReferences\nSmith J 2001")
    assert "Smith" not in plain and plain.startswith("Intro")


def test_stav_zpracovani_a_cas_na_docling(mereni, model, settings, docling):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = _article()
    Article.objects.filter(pk=article.pk).update(
        ai_writing_started_at=timezone.now() - timedelta(minutes=5),
        ai_writing_model="testovaci-model", ai_writing_part=ai_draft.PART_PDF)
    state = admin.get(f"/clanky/{article.pk}/ai/").content.decode()
    assert state.startswith("čte PDF i s tabulkami (Docling)")
    article.refresh_from_db()
    assert article.ai_writing                       # 5 min < dotazy na model + čas na Docling
    settings.PDF_READER = "pypdf"
    assert ai_draft.clear_stalled(article)          # bez Doclingu by to už bylo zaseknuté


def test_prikaz_stahne_modely_vyzkousi_a_zapne(db, docling, settings, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("LLM_ENABLED=1\n", encoding="utf-8")
    settings.ENV_FILE = str(env)
    target = tmp_path / "nove-modely"
    settings.DOCLING_DIR = str(target)
    docling.markdown = MARKDOWN
    out = io.StringIO()
    call_command("pripravit_cteni_pdf", "--zapnout", stdout=out)
    text = out.getvalue()
    assert len(docling.downloads) == 1
    kwargs = docling.downloads[0]
    assert kwargs["with_layout"] and kwargs["with_tableformer"] and kwargs["with_rapidocr"]
    assert not kwargs["with_code_formula"] and not kwargs["with_picture_classifier"]
    assert (target / command.MARKER).exists()
    assert "ukázkové PDF s tabulkou" in text and "tabulek 1" in text
    assert "první tabulka:" in text and ROW in text
    assert "PDF_READER=docling" in env.read_text(encoding="utf-8")
    assert docling.calls[-1]["ocr"] is False and str(docling.calls[-1]["modely"]) == str(target)

    out = io.StringIO()
    call_command("pripravit_cteni_pdf", "--zapnout", stdout=out)
    assert len(docling.downloads) == 1 and "už jsou stažené" in out.getvalue()
    assert "už je v .env zapnuté" in out.getvalue()

    # vlastní PDF; zkouška selže → čtení se nezapne
    env.write_text("PDF_READER=pypdf\n", encoding="utf-8")
    sample = tmp_path / "clanek.pdf"
    sample.write_bytes(make_pdf(TEXT))
    docling.fail = RuntimeError("model se nenačetl")
    with pytest.raises(CommandError, match="Docling PDF nepřečetl"):
        call_command("pripravit_cteni_pdf", "--zapnout", "--jen-zkouska",
                     "--soubor", str(sample), stdout=io.StringIO())
    assert env.read_text(encoding="utf-8") == "PDF_READER=pypdf\n"

    # knihovna chybí → poradí, jak ji nainstalovat
    monkeypatch.setattr(pdf_reader, "installed", lambda: False)
    with pytest.raises(CommandError, match="requirements/docling.txt"):
        call_command("pripravit_cteni_pdf", stdout=io.StringIO())


def test_ukazkove_pdf_cte_i_pypdf():
    text = ai_draft.read_pdf(io.BytesIO(command.sample_pdf())).text
    assert len(text) > ai_draft.MIN_PDF_TEXT                 # není to „sken“
    assert "Jump height (cm) 34.2 (4.1) 27.5 (3.6)" in text


def test_precteny_text_se_neprenasi(db):
    from apps.catalog import transfer

    Article.objects.create(title="A", doi="10.1/a", pdf_text="celý text", pdf_cteni={"x": 1})
    item = next(a for a in transfer._articles() if a["doi"] == "10.1/a")
    assert "pdf_text" not in item and "pdf_cteni" not in item and "title" in item
