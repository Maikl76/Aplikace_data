"""
Článek z PDF – i bez DOI (Přidat článek → Nahrát PDF). DOI v PDF → údaje
z PubMedu ověřené podle názvu v PDF; bez DOI vypíše název, autory, zdroj a rok
AI a aplikace ověří, že v textu první strany stojí. Abstrakt se vezme z textu.
Do PubMedu se posílá nanejvýš DOI – v testech se nevolá vůbec (náhrada).
"""

import io
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from apps.core import access
from apps.core.models import AuditLog, Role, User
from apps.evidence import ai_draft, lookup, pdf_article
from apps.evidence.models import Article
from apps.evidence.steps import article_steps
from tests.test_clanky_ai import NIC, ODPOVED, TEXT, _admin, _form, media  # noqa: F401
from tests.test_llm import mereni, model  # noqa: F401  (fixtury)

TITLE = "Shoulder rotation strength and serve velocity in junior tennis players"
DOI = "10.1080/02640414.2019.1234567"
ABSTRACT = [
    "Background: Serve velocity is a key performance factor in tennis and depends on",
    "shoulder internal rotation strength. Methods: Twelve male junior players performed",
    "isokinetic shoulder tests at 60 and 180 deg/s and ten maximal serves measured by radar.",
    "Results: Internal rotation peak torque correlated with serve velocity (r = 0.67) while",
    "the IR/ER ratio below 1.0 was associated with shoulder pain. Conclusions: Shoulder",
    "strength testing should be part of regular screening in junior tennis players.",
]
FOUND = {"title": TITLE, "authors": "Novak P, Svoboda K, Dvorak M",
         "journal": "Journal of Sports Sciences", "year": 2019, "doi": DOI, "pmid": "31234567",
         "url": "https://pubmed.ncbi.nlm.nih.gov/31234567/",
         "abstract": "Exact abstract from PubMed.", "evidence_level": "", "source": "PubMed"}

TITLE_B = "Grip strength asymmetry in youth judo athletes"
ABSTRACT_B = [
    "Purpose: Grip strength asymmetry may indicate overuse in judo. Methods: Forty youth",
    "judo athletes performed three maximal grip trials with each hand on a hand dynamometer.",
    "Results: The dominant hand was stronger by eleven percent on average and asymmetry",
    "above fifteen percent was found in one quarter of athletes. Conclusions: Grip strength",
    "asymmetry should be monitored in youth judo programmes.",
]
UDAJE_B = {"nazev": TITLE_B, "autori": "Mala J, Velky T",
           "zdroj": "Proceedings of the Sport Science Conference", "rok": 2021}


def pdf_bytes(lines, info=None) -> bytes:
    """PDF s textovou vrstvou (Helvetica) a případně s metadaty souboru (Info)."""
    def esc(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = "BT /F1 9 Tf 40 800 Td 11 TL " + " ".join(f"({esc(x)}) '" for x in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    if info:
        objects.append("<< " + " ".join(f"/{k} ({esc(v)})" for k, v in info.items()) + " >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    trailer = f"/Size {len(objects) + 1} /Root 1 0 R" + (" /Info 6 0 R" if info else "")
    out.write(f"trailer\n<< {trailer} >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def lines_a(doi_line=f"https://doi.org/{DOI}"):
    return ["Journal of Sports Sciences 2019, 37(4): 401-409", doi_line, TITLE,
            "Petr Novak, Karel Svoboda, Martin Dvorak", "Abstract", *ABSTRACT,
            "Keywords: tennis, shoulder, isokinetic", "Introduction", *TEXT]


def lines_b(extra=()):
    return ["Proceedings of the Sport Science Conference 2020, Prague", TITLE_B,
            "Jana Mala, Tomas Velky", "Abstract", *ABSTRACT_B, "Keywords: judo, grip",
            "Introduction", *extra, *TEXT]


def upload(lines, name="clanek.pdf", info=None):
    return SimpleUploadedFile(name, pdf_bytes(lines, info), content_type="application/pdf")


@pytest.fixture
def pubmed(monkeypatch):
    """Náhrada PubMedu/Crossrefu: vrací připravené údaje a pamatuje si dotazy."""
    calls = []

    def fake(identifier):
        calls.append(identifier)
        if fake.error:
            raise lookup.LookupError_(fake.error)
        return dict(fake.found)

    fake.found, fake.error, fake.calls = FOUND, "", calls
    monkeypatch.setattr(lookup, "lookup", fake)
    return fake


def _messages(response):
    return [str(m) for m in response.context["messages"]] if response.context else []


# --- DOI v PDF -------------------------------------------------------------------------------

def test_pdf_s_doi_udaje_z_pubmedu(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    model.replies = [json.dumps({**ODPOVED, "mereno": []}), NIC]
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_a()), "ulozit_pdf": "1"},
                          follow=True)
    article = Article.objects.get()
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    assert pubmed.calls == [DOI]                               # ven šlo jen DOI
    assert article.title == TITLE and article.authors == FOUND["authors"]
    assert article.journal == FOUND["journal"] and article.year == 2019
    assert article.doi == DOI and article.pmid == "31234567"
    assert article.abstract == "Exact abstract from PubMed."   # přesný abstrakt má přednost
    assert article.status == Article.Status.SUGGESTED and article.pdf
    assert AuditLog.objects.filter(object_id=str(article.pk), detail__z_pdf=True).exists()
    assert "Údaje doplněny podle DOI z PDF (PubMed)." in " ".join(_messages(response))

    # údaje má – AI je nevypisuje, jen článek zpracuje (oba kroky)
    assert len(model.requests) == 2
    assert '"udaje"' not in model.requests[0]["body"]["messages"][0]["content"]
    assert "Novak P, Svoboda K" in model.requests[0]["body"]["messages"][1]["content"]
    article.refresh_from_db()
    assert article.ai_draft["hlavni_zjisteni"].startswith("Síla vnitřní rotace")
    assert "udaje" not in article.ai_draft
    html = response.content.decode()
    assert "data-udaje-od-ai" not in html and "data-duplikat" not in html
    assert article_steps(article)[0]["done"]

    # stejné PDF podruhé – článek už v knihovně je
    again = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_a())}, follow=True)
    assert again.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    assert "Tento článek už v knihovně je." in _messages(again)
    assert Article.objects.count() == 1 and pubmed.calls == [DOI] and len(model.requests) == 2


def test_doi_z_metadat_a_bez_internetu(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    pubmed.error = "Nepodařilo se spojit s PubMedem ani Crossrefem."
    udaje = {"nazev": TITLE, "autori": "Novak P, Svoboda K, Dvorak M",
             "zdroj": "Journal of Sports Sciences", "rok": 2019}
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": udaje}), NIC]
    info = {"Title": TITLE, "Subject": f"J Sports Sci 2019. doi:{DOI}"}
    admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_a(doi_line=""), info=info)})
    article = Article.objects.get()
    assert pubmed.calls == [DOI]
    # bez internetu: DOI z metadat je jisté – uloží se; název z metadat v PDF stojí
    assert article.doi == DOI and article.title == TITLE and not article.authors
    assert article.abstract.startswith("Background: Serve velocity is a key")   # z textu PDF
    assert article.abstract.endswith("junior tennis players.")
    system = model.requests[0]["body"]["messages"][0]["content"]
    assert '"udaje"' in system and '"abstrakt"' not in system  # abstrakt už má
    article.refresh_from_db()
    assert article.ai_draft["udaje_k_overeni"] == []
    page = admin.get(f"/clanky/{article.pk}/")
    initial = page.context["form"].initial
    assert initial["authors"] == "Novak P, Svoboda K, Dvorak M" and initial["year"] == 2019
    assert "title" not in initial or initial["title"] == TITLE  # název AI nepřepisuje
    assert "V textu PDF jsou ověřené." in page.content.decode()


def test_doi_jineho_clanku_a_udaje_od_ai(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    earlier = Article.objects.create(title="Hamstring injuries in football",
                                     doi="10.1016/j.jsams.2015.01.002")
    pubmed.found = {**FOUND, "title": earlier.title, "doi": earlier.doi, "pmid": "111"}
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": UDAJE_B}), NIC]
    extra = ["This study extends earlier work 10.1016/j.jsams.2015.01.002 on asymmetry."]
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_b(extra), "judo.pdf")},
                          follow=True)
    # DOI bez popisku patří jinému článku: není to duplicita a údaje vypíše AI
    article = Article.objects.exclude(pk=earlier.pk).get()
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    assert pubmed.calls == ["10.1016/j.jsams.2015.01.002"]
    assert article.title == "Článek z PDF: judo.pdf" and article.doi == ""
    assert article.abstract.startswith("Purpose: Grip strength asymmetry may indicate")
    assert not article_steps(article)[0]["done"]
    assert "Chybí název" in article_steps(article)[0]["text"]

    system, user = (m["content"] for m in model.requests[0]["body"]["messages"])
    assert '"udaje"' in system and "Jana Mala, Tomas Velky" in user
    assert "Článek z PDF" not in user                       # prozatímní název model nemate
    article.refresh_from_db()
    assert article.ai_draft["udaje"]["nazev"] == TITLE_B
    assert article.ai_draft["udaje_k_overeni"] == ["rok"]    # v PDF stojí 2020
    # stránka nálezů ukáže název od AI a co je potřeba ověřit; pole jsou v Podrobnostech článku
    html = response.content.decode()
    assert TITLE_B in html and "V textu první strany není: rok" in html
    page = admin.get(f"/clanky/{article.pk}/")
    html = page.content.decode()
    assert "data-udaje-od-ai" in html
    assert "V textu první strany jsem nenašel: <strong>rok</strong>" in html
    initial = page.context["form"].initial
    assert initial["title"] == TITLE_B and initial["authors"] == "Mala J, Velky T"
    assert initial["journal"] == UDAJE_B["zdroj"] and initial["year"] == 2021
    assert initial["abstract"] == article.abstract           # abstrakt z textu PDF AI nemění

    # kurátor rok opraví a uloží – článek bez DOI je identifikovaný
    admin.post(f"/clanky/{article.pk}/", _form(article, title=TITLE_B, authors="Mala J, Velky T",
                                               journal=UDAJE_B["zdroj"], year=2020))
    article.refresh_from_db()
    assert article.title == TITLE_B and article.ai_draft is None
    step = article_steps(article)[0]
    assert step["done"] and step["text"] == "Název, autoři, zdroj a rok (článek bez DOI)."


def test_pdf_bez_doi_hlida_duplicitu_podle_nazvu(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    same = Article.objects.create(title="GRIP strength asymmetry in youth judo athletes.")
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": UDAJE_B}), NIC]
    info = {"Title": "Microsoft Word - judo_final_v3.docx"}
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_b(), "judo.pdf", info)},
                          follow=True)
    assert pubmed.calls == []                                  # bez DOI se nic nehledá
    article = Article.objects.exclude(pk=same.pk).get()
    assert article.title == "Článek z PDF: judo.pdf"          # „Microsoft Word…“ název není
    html = response.content.decode()
    assert "data-duplikat" in html and f'href="/clanky/{same.pk}/nalezy/"' in html


def test_sken_a_chybne_soubory(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    scan = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(["Scanned page 1"])}, follow=True)
    assert "PDF neobsahuje text (asi je to sken)" in " ".join(_messages(scan))
    assert scan.redirect_chain[-1][0] == "/clanky/novy/"
    word = SimpleUploadedFile("clanek.docx", b"PK\x03\x04", content_type="application/msword")
    assert "Nahrajte článek jako PDF." in _messages(
        admin.post("/clanky/z-pdf/", {"pdf_soubor": word}, follow=True))
    assert "Vyberte PDF článku." in _messages(admin.post("/clanky/z-pdf/", {}, follow=True))
    broken = SimpleUploadedFile("rozbite.pdf", b"%PDF-1.4 nic", content_type="application/pdf")
    assert "PDF se nepodařilo přečíst" in " ".join(_messages(
        admin.post("/clanky/z-pdf/", {"pdf_soubor": broken}, follow=True)))
    assert admin.get("/clanky/z-pdf/").status_code == 405

    laborant = User.objects.create(username="lab2", organization=session.organization,
                                   role=Role.LAB)
    access.grant(laborant, configured=True, articles=False)    # laborant články nespravuje
    client = Client()
    client.force_login(laborant)
    response = client.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_a())})
    assert response.status_code == 403                         # zápis v Článcích jen s oprávněním
    assert not Article.objects.exists() and model.requests == [] and pubmed.calls == []


def test_bez_ai(mereni, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    page = admin.get("/clanky/novy/").content.decode()
    assert 'id="z-pdf"' in page and "Nahrát PDF a doplnit údaje podle DOI" in page
    assert "Jazykový model není zapnutý" in page

    # bez DOI a bez AI článek z PDF nevznikne – údaje by nikdo nevyplnil
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_b())}, follow=True)
    assert response.redirect_chain[-1][0] == "/clanky/novy/"
    assert "V PDF jsem nenašel DOI. AI není zapnutá" in " ".join(_messages(response))
    assert not Article.objects.exists()

    # s DOI ano – údaje jsou z PubMedu
    response = admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(lines_a())}, follow=True)
    article = Article.objects.get()
    assert article.title == TITLE and article.ai_draft is None and not article.pdf
    assert "AI není zapnutá – co má zpráva použít, doplňte ručně." in " ".join(_messages(response))


def test_uprava_clanku_pdf_s_doi_doplni_prazdna_pole(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = Article.objects.create(title="Serve velocity and shoulder strength (vlastní název)")
    pubmed.found = {**FOUND, "title": TITLE}
    model.replies = [json.dumps({**ODPOVED, "mereno": []}), NIC]
    response = admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai",
                                                          pdf_soubor=upload(lines_a())),
                          follow=True)
    article.refresh_from_db()
    assert pubmed.calls == [DOI]
    assert article.title.endswith("(vlastní název)")          # vyplněné pole zůstane
    assert article.authors == FOUND["authors"] and article.doi == DOI and article.year == 2019
    assert article.abstract == "Exact abstract from PubMed."
    assert "Článek uložen. Údaje doplněny podle DOI z PDF (PubMed). AI čte celý text" in " ".join(
        _messages(response))
    assert '"udaje"' not in model.requests[0]["body"]["messages"][0]["content"]


def test_abstrakt_od_ai_jen_kdyz_v_pdf_stoji(mereni, model, media, pubmed):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    no_heading = ["Proceedings of the Sport Science Conference 2020, Prague", TITLE_B,
                  "Jana Mala, Tomas Velky", *ABSTRACT_B, *TEXT]
    invented = {**UDAJE_B, "rok": 2020, "abstrakt": "Grip strength matters a lot in judo. "
                "Coaches should test it every week in all youth athletes."}
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": invented}), NIC]
    admin.post("/clanky/z-pdf/", {"pdf_soubor": upload(no_heading), "ulozit_pdf": "1"})
    article = Article.objects.get()
    assert article.abstract == ""                              # bez nadpisu „Abstract“
    assert '"abstrakt"' in model.requests[0]["body"]["messages"][0]["content"]
    article.refresh_from_db()
    assert article.ai_draft["udaje"]["abstrakt"] == ""         # vymyšlený abstrakt se nepoužije
    assert article.ai_draft["udaje_k_overeni"] == []

    literal = {**invented, "abstrakt": " ".join(ABSTRACT_B)}
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "udaje": literal}), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai"))
    article.refresh_from_db()
    assert article.ai_draft["udaje"]["abstrakt"].startswith("Purpose: Grip strength")


# --- pomocné funkce --------------------------------------------------------------------------

def test_doi_v_pdf():
    assert pdf_article.find_doi([f"J Sports Sci. doi:{DOI}"], "") == (DOI, True)
    assert pdf_article.find_doi([], f"Available at https://doi.org/{DOI}.") == (DOI, True)
    assert pdf_article.find_doi([], "DOI: 10.1000/ABC-1;") == ("10.1000/ABC-1", True)
    assert pdf_article.find_doi([], "see (10.5555/plain) and doi:10.1/x") == ("10.5555/plain",
                                                                                False)
    assert pdf_article.find_doi([], "see 10.5555/plain and doi: 10.1234/own") == (
        "10.1234/own", True)                                   # s popiskem má přednost
    assert pdf_article.find_doi(["Microsoft Word"], "No identifier here.") == ("", False)


def test_nazev_abstrakt_a_overeni():
    assert pdf_article.title_in("Performance of junior players", "Perfor-\nmance of Junior players")
    assert not pdf_article.title_in("Hamstring injuries in football", "Grip strength in judo")
    assert pdf_article.same_title("Grip Strength – asymmetry!", "grip strength asymmetry")
    assert not pdf_article.same_title("", "")

    first = "\n".join(["Title", "ABSTRACT:", *ABSTRACT_B, "Key words: judo", "Body text."])
    found = pdf_article.heuristic_abstract(first)
    assert found.startswith("Purpose:") and found.endswith("programmes.")
    assert pdf_article.heuristic_abstract("Abstract\nToo short.\nIntroduction\n...") == ""
    assert pdf_article.heuristic_abstract("No heading at all. " * 40) == ""

    data, unverified = pdf_article.verify_biblio(
        {"nazev": TITLE_B, "autori": "Mala J, Novotny P, Cerny K", "zdroj": "Nature Medicine",
         "rok": 2020, "abstrakt": "Something else entirely written by the model here."},
        "\n".join(lines_b()))
    assert unverified == ["autoři", "časopis / sborník"]       # 1 ze 3 příjmení, jiný zdroj
    assert data["abstrakt"] == ""
    data, _ = pdf_article.verify_biblio({"abstrakt": "x"}, "", abstract="Z textu PDF.")
    assert data["abstrakt"] == "Z textu PDF."


def test_prozatimni_nazev_a_literatura_na_prvni_strane():
    content = ai_draft.read_pdf(io.BytesIO(pdf_bytes(
        [TITLE_B, "Jana Mala", *ABSTRACT_B, "References",
         "Novak P. Older study. doi:10.9999/cited.1"], info={"Title": TITLE_B})))
    assert "Older study" not in content.first and "10.9999" not in content.first
    assert pdf_article.find_doi(content.meta, content.first) == ("", False)
    assert pdf_article.placeholder_title(content, "x.pdf") == TITLE_B
    content.meta_title = "Untitled"
    assert pdf_article.placeholder_title(content, "x.pdf") == "Článek z PDF: x.pdf"
    content.meta_title = "Completely different title of something"
    assert pdf_article.placeholder_title(content, "") == "Článek z PDF: bez názvu"
    assert pdf_article.is_placeholder("Článek z PDF: x.pdf")


def test_popis_clanku_bez_autora_a_roku():
    assert str(Article(title="Název", authors="Novák J, Malá K", year=2022)) == "Novák J (2022): Název"
    assert str(Article(title="Název", authors="Novák J")) == "Novák J: Název"
    assert str(Article(title="Název", year=2020)) == "Název (2020)"
    assert str(Article(title="Článek z PDF: x.pdf")) == "Článek z PDF: x.pdf"   # ne „? (None): …“
