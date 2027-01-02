"""
Historie (Nastavení → Další nastavení): co aplikace zapíše, to řekne česky, a čte ji jen správce.
Nahradila administraci Djanga; i to ostatní, kvůli čemu se do ní chodilo, je v aplikaci.
"""

import ast
import re
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.core import history
from apps.core.models import AuditLog, Organization, Role
from apps.measurements.models import RawFile, TestSession
from apps.reports import services
from apps.reports.models import Report
from apps.subjects.forms import SubjectForm
from apps.subjects.models import Subject
from tests.test_koncept_a_doruceni import _day, _measure, _user, org  # noqa: F401
from tests.test_novy_sportovec import form, lab  # noqa: F401

PDF, JPG = b"%PDF-1.7 podpis", b"\xff\xd8\xff\xe0 podpis"


def _log(user, action="update", kind="Organization", pk="", code="", **detail):
    return AuditLog.objects.create(user=user, action=action, object_type=kind, object_id=str(pk),
                                   subject_code=code, detail=detail)


def test_kazda_podrobnost_ma_ceske_jmeno():
    """Klíč z ``record(…, klíč=hodnota)`` by jinak v Historii stál tak, jak je v kódu."""
    known = history.PLAIN | history.HIDDEN | {*history.SAID, *history.LABELS, *history.SWITCHES,
                                              "subject_code"}
    missing = set()
    for path in Path(settings.BASE_DIR, "apps").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "record(" in text and "migrations" not in path.parts:
            missing |= {f"{k.arg} ({path.name})" for node in ast.walk(ast.parse(text))
                        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "record"
                        for k in node.keywords if k.arg and k.arg not in known}
    assert not missing


def test_rekne_cesky_kdo_co_udelal_a_jde_v_ni_vybirat(org):  # noqa: F811
    _, spravce = _user(org, Role.ADMIN, "spravce")
    laborant, client = _user(org, Role.LAB, "laborant")
    d = _day(org)
    for _ in range(2):
        client.get(reverse("subject_detail", args=[d["subject"].pk]))
    _log(laborant, kind="ProtocolRun", pk=d["run_cmj"].pk, code="FTVS-0001", hodnot=2, smazano=0,
         zmeny=[{"co": "Výška, 1. pokus", "puvodne": "30", "nove": "45"}], duvod_opravy="překlep")

    def page(**choice):
        html = spravce.get(reverse("history"), choice).content.decode()
        return " ".join(re.sub(r"<[^>]+>", " ", html.split('id="filtry"')[1]).split())

    changes = page()
    day = history.datum(d["session"].date)
    assert f"změna Test CMJ, {day} ·" in changes and "Dnes, " in changes
    assert "Výška, 1. pokus: 30 → 45 · uložené hodnoty: 2 · důvod: překlep" in changes
    # otevření mají svůj výběr a stejná hned po sobě jsou jeden řádek
    assert "Karta klienta" not in changes
    assert "laborant otevření Karta klienta ·" in page(co="otevreni") and "2×" in page(co="otevreni")
    nothing = "Tomuhle výběru nic neodpovídá."
    assert "→ 45" in page(kdo=laborant.pk, klient="ftvs-0001", den=history.timezone.localdate())
    assert nothing in page(klient="FTVS-0999") and nothing in page(den="2020-01-01")
    assert "→ 45" in page(den="nesmysl", kdo="nikdo", co="cokoli", pred="x")
    assert "→ 45" in page(den="9999-12-31", kdo="9" * 30, pred="9" * 30)
    # Enter v poli odešle první tlačítko formuláře: musí držet výběr, který je zrovna vidět
    html = spravce.get(reverse("history"), {"co": "otevreni"}).content.decode()
    assert re.search(r'id="filtry".*?<button name="co" value="(\w+)"', html, re.S)[1] == "otevreni"


def test_starsi_zaznamy_po_strankach(org, monkeypatch):  # noqa: F811
    admin, spravce = _user(org, Role.ADMIN, "spravce")
    monkeypatch.setattr(history, "PAGE", 2)
    for n in range(3):
        _log(admin, nastaveni="pracoviste", nazev=f"Laboratoř {n}")
    html = spravce.get(reverse("history")).content.decode()
    assert "Laboratoř 2" in html and "Laboratoř 0" not in html
    older = spravce.get(reverse("history") + re.search(r'href="(\?[^"]*pred=\d+)"', html)[1])
    assert "název: Laboratoř 0" in older.content.decode()


def test_vety_bez_kodu_a_bez_opakovani(org):  # noqa: F811
    admin, _ = _user(org, Role.ADMIN, "spravce")
    admin.first_name, admin.last_name = "Eva", "Malá"
    admin.save()
    d = _day(org)
    draft = services.build_draft(d["session"], user=admin)

    def said(entry):
        line, = history.lines([entry], admin)
        return f"{line.title} | {line.text}"

    assert said(_log(admin, kind="Report", pk=draft.pk, code="FTVS-0001", akce="stazeni_z_obehu",
                     duvod="záměna klienta")) == (
        f"Zpráva {draft.report_number} pro klienta | stažená z oběhu · důvod: záměna klienta")
    # smazaná věc má jméno z podrobností a neopakuje ho
    assert said(_log(admin, "delete", "TestKind", 999, produkt="Izokinetika", testu=2)) == (
        "Produkt Izokinetika | testy: 2")
    assert said(_log(admin, kind="User", pk=admin.pk, kolega="spravce", nastaveni="pristup",
                     names=True, measure=False, reports_release=True)) == (
        "Účet Eva Malá | nově smí: Jména klientů, Vydávat zprávy · už nesmí: Zadávat měření "
        "a nahrávat soubory")
    assert said(_log(admin, "delete", "User", 999, kolega="jan.novak", jmeno="Jan Novák")) == (
        "Účet jan.novak | Jan Novák")
    assert said(_log(admin, "delete", "TestSession", 999, "FTVS-0001", datum="2026-12-29",
                     testy=["CMJ"])) == "Testovací den 29. 12. 2026 | testy: CMJ"
    # nula nic neříká a pořadí je pevné (PostgreSQL to, jak se podrobnosti zapsaly, nedrží)
    assert said(_log(admin, duvod="zkouška", osob=0, MDC_a_SWC_pro="Tenis",
                     nastaveni="pracoviste")) == (
        "Nastavení | pracoviště · MDC a SWC pro: Tenis · důvod: zkouška")
    assert history.noun(AuditLog(object_type="Report")) == "zpráva"     # i v portálu klienta


def test_spravce_vidi_jen_sve_pracoviste(org):  # noqa: F811
    admin, spravce = _user(org, Role.ADMIN, "spravce")
    other, _ = _user(Organization.objects.create(name="Jiná", short_name="jina"), Role.ADMIN, "x")
    _log(other, nazev="Cizí laboratoř")
    _log(admin, nazev="Naše laboratoř")
    html = spravce.get(reverse("history")).content.decode()
    assert "Naše laboratoř" in html and "Cizí laboratoř" not in html


# --- co se dřív dělalo v administraci ----------------------------------------------------------

def test_podepsany_souhlas_se_prilozi_u_klienta(lab,  # noqa: F811
                                                django_capture_on_commit_callbacks):
    _, sport, client = lab

    def save(url, **extra):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(url, form(sport, **extra))
        return response, {c.scope: c.document.name for s in Subject.objects.all()
                          for c in s.consents.all()}

    bad = SimpleUploadedFile("souhlas.pdf", b"<html><script>")
    response, _ = save("/klienti/novy/", consent_document=bad)
    assert "jako PDF nebo fotku" in response.content.decode() and not Subject.objects.exists()
    scan = SimpleUploadedFile("Jana Nováková.pdf", PDF)
    response, _ = save("/klienti/novy/", consents=[], consent_document=scan)
    assert "Zaškrtněte, k čemu" in response.content.decode() and not Subject.objects.exists()

    # jeden papír platí pro všechny zaškrtnuté a jeho název jméno klienta nenese
    _, first = save("/klienti/novy/", consent_document=SimpleUploadedFile("Jana.pdf", PDF))
    assert set(first) == {"testing", "longitudinal"} and len(set(first.values())) == 1
    assert "Jana" not in first["testing"] and first["testing"].endswith(".pdf")
    subject = Subject.objects.get()
    edit = f"/klienti/{subject.pk}/upravit/"
    page = client.get(edit).content.decode()
    assert "Podepsané dokumenty" in page and "administrac" not in page
    shown = client.get(reverse("consent_document", args=[subject.consents.first().pk]))
    assert b"".join(shown.streaming_content) == PDF

    # další souhlas dostane nový papír, k dřívějším patří dál ten jejich
    three = ["testing", "longitudinal", "research"]
    _, second = save(edit, consents=three, consent_document=SimpleUploadedFile("x.heic", JPG))
    assert second["testing"] == first["testing"] and second["research"].endswith(".jpg")
    # všechny už dokument mají: nový (správný sken) je nahradí a starý soubor nezůstane
    _, third = save(edit, consents=three, consent_document=SimpleUploadedFile("y.pdf", PDF))
    assert len(set(third.values())) == 1 and default_storage.exists(third["testing"])
    assert not default_storage.exists(first["testing"])
    assert not default_storage.exists(second["research"])
    assert "consent_document" not in SubjectForm(identity=False).fields


def test_den_s_hodnotami_smaze_jen_spravce_ktery_opise_kod(org):  # noqa: F811
    laborant, client = _user(org, Role.LAB, "laborant")
    _, spravce = _user(org, Role.ADMIN, "spravce")
    d = _day(org)
    session, url = d["session"], reverse("session_delete", args=[d["session"].pk])
    detail = reverse("session_detail", args=[session.pk])
    _measure(d["run_cmj"], d["cmj_m"], 30)
    draft = services.build_draft(session, user=laborant)
    raw = RawFile.objects.create(protocol_run=d["run_cmj"], original_name="skok.csv")
    assert "Smazat i s hodnotami" not in client.get(detail).content.decode()
    client.post(url, {"potvrzeni": "FTVS-0001"})
    spravce.post(url, {"potvrzeni": "FTVS-0002"})
    # s vydanou zprávou den nesmaže nikdo
    Report.objects.filter(pk=draft.pk).update(status=Report.Status.RELEASED)
    page = spravce.get(detail).content.decode()
    assert draft.report_number in page and "Smazat i s hodnotami" not in page
    answer = spravce.post(url, {"potvrzeni": "FTVS-0001"}, follow=True).content.decode()
    assert f"je vydaná zpráva {draft.report_number}, proto smazat nejde" in answer
    assert TestSession.objects.filter(pk=session.pk).exists()

    Report.objects.filter(pk=draft.pk).update(status=Report.Status.DRAFT)
    page = spravce.get(detail).content.decode()
    assert "(hodnot: 1, rozepsaných zpráv: 1)" in page and "Smazat i s hodnotami" in page
    spravce.post(url, {"potvrzeni": " ftvs-0001 "})
    assert not TestSession.objects.exists() and not Report.objects.exists()
    raw.refresh_from_db()                                # originál z přístroje zůstává
    assert raw.protocol_run is None
    entry = AuditLog.objects.get(action=AuditLog.Action.DELETE, object_type="TestSession")
    assert entry.detail["smazano"] == "hodnot: 1, rozepsaných zpráv: 1"


def test_ucet_bez_pracoviste_dostane_po_prihlaseni_to_jedine(org):  # noqa: F811
    first, _ = _user(None, Role.ADMIN, "zalozeny-prikazem")
    first.refresh_from_db()
    assert first.organization == org
    Organization.objects.create(name="Druhá", short_name="druha")      # tady se musí vybrat
    second, _ = _user(None, Role.ADMIN, "dalsi")
    second.refresh_from_db()
    assert second.organization is None
