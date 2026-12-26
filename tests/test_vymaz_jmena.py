"""
Výmaz osobních údajů klienta (Anonymizovat): jméno nezůstane nikde – ani ve vydané zprávě,
v jejím PDF, v poznámkách a v záznamech, které psal člověk. Čísla a citace se nemění.
"""

import io
import json
import re
from datetime import date, datetime

import pytest
from django.apps import apps
from django.db import models
from django.test import Client
from django.utils import timezone

from apps.catalog.models import TestBattery
from apps.core.models import AuditLog, Role, User
from apps.measurements.models import TestSession
from apps.reports import services as reports
from apps.reports import team
from apps.reports.models import Audience, Report, ReportDelivery
from apps.subjects import erase
from apps.subjects.models import Goal, Subject
from apps.subjects.search import plain
from tests.test_import_otazky import ADAM, PETR, lab, nahraj, radky, soubor  # noqa: F401
from tests.zpravy import Stranka

KOD = "FTVS-0001"


def jmena(first="Adam", last="Smyšlený"):
    return erase.Names(KOD, (first, last))


# --- poznat jméno v textu ------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "ceka"), [
    ("Adame, jen tak dál.", f"{KOD}, jen tak dál."),
    ("S Adamem Smyšleným jsme mluvili.", f"S {KOD} jsme mluvili."),
    ("Smyšlenému se daří, Adamův skok je lepší.", f"{KOD} se daří, {KOD} skok je lepší."),
    ("SMYŠLENÝ Adam", KOD),
    ("Adam Smyšlený (FTVS-0001)", KOD),
    ("FTVS-0001 (Adam Smyšlený)", KOD),
    ("Dobrý výsledek, tak dál.", "Dobrý výsledek, tak dál."),
    ("smyšlený příběh", "smyšlený příběh"),                    # malé písmeno = obyčejné slovo
    ("Adamantin a Smyšlenky", "Adamantin a Smyšlenky"),
    ("", ""),
])
def test_jmeno_se_pozna_i_sklonovane(text, ceka):
    assert jmena().clean(text) == ceka


@pytest.mark.parametrize(("first", "last", "jsou", "nejsou"), [
    ("Eva", "Němcová", ["Evo", "Evy", "Evou", "Němcovou", "Eva Němcová"], ["Evropa", "Evidence"]),
    ("Marek", "Novák", ["Marku", "Markovi", "Novákem", "Nováku"], ["Markéta", "Novela"]),
    ("Blanka", "Straková", ["Blance", "Blanko", "Strakové"], ["Blankyt"]),
    ("Jiří", "Krejčí", ["Jiřího", "Jiřím Krejčím"], ["Jiřina"]),
    ("Vít", "Dvořák", ["Víta", "Vítem Dvořákem"], ["Vítám vás"]),
    ("Naďa", "Malá", ["Naďo", "Nadě Malé"], ["Nad hlavou", "Naděje"]),
    ("Anna Marie", "van der Berg", ["Anny Marie van der Berg", "Anno"], ["van der Waals"]),
])
def test_ruzna_jmena(first, last, jsou, nejsou):
    names = jmena(first, last)
    assert {t: names.clean(t) for t in jsou} == dict.fromkeys(jsou, KOD)
    assert {t: names.clean(t) for t in nejsou} == {t: t for t in nejsou}


def test_v_tymove_zprave_muze_byt_krestni_jmeno_nekoho_jineho():
    text = "Adam zlepšil sprint, Smyšlený výskok."
    assert jmena().clean(text, others=True) == f"Adam zlepšil sprint, {KOD} výskok."


def test_ve_vydane_zprave_se_nemeni_citace_ani_vety_z_aplikace():
    html = ('<p class="meta">Adam Dřívější (FTVS-0001) · Tenis</p><p>Zpráva klienta (FTVS-0001)</p>'
            '<p>Smyšlený rozdíl je malý.</p><p>Adame,&nbsp;jen tak &amp; dál.</p>'
            '<li>Smyšlený A, Novák P. Skok a síla. 2020.</li>')
    assert jmena().clean_html(html, ["Adame, jen tak & dál.\nDalší věta."]) == (
        '<p class="meta">FTVS-0001 · Tenis</p><p>Zpráva klienta (FTVS-0001)</p>'
        '<p>Smyšlený rozdíl je malý.</p><p>FTVS-0001,&nbsp;jen tak &amp; dál.</p>'
        '<li>Smyšlený A, Novák P. Skok a síla. 2020.</li>')


# --- celý výmaz ----------------------------------------------------------------------------------

def kde_je(*slova) -> list[str]:
    """Všechna místa v databázi, kde je některé ze slov čitelně napsané."""
    out = set()
    for model in apps.get_models():
        fields = [f.attname for f in model._meta.concrete_fields
                  if isinstance(f, models.CharField | models.TextField | models.JSONField
                                | models.FileField)]
        for row in model.objects.values_list(*fields) if fields else ():
            for name, value in zip(fields, row, strict=True):
                text = json.dumps(value, ensure_ascii=False) if isinstance(value, dict | list) else value
                if re.search(rf"\b(?:{'|'.join(slova)})", plain(str(text or ""))):
                    out.add(f"{model._meta.label}.{name}")
    return sorted(out)


def _spravce(lab):  # noqa: F811
    client = Client()
    client.force_login(User.objects.create(username="sp", organization=lab["org"], role=Role.ADMIN))
    return client


def _objednavka(lab, session):  # noqa: F811
    from apps.booking import services as booking
    from apps.booking.models import BookingRequest, Participant, Slot

    slot = Slot.objects.create(organization=lab["org"],
                               start=timezone.make_aware(datetime(2026, 3, 1, 9)))
    request = BookingRequest.objects.create(organization=lab["org"], slot=slot,
                                            goal_note="Adam chce hrát ligu")
    request.set_contact("Jana Smyšlená", "jana@example.cz", "777")
    request.save()
    participant = Participant(request=request, subject=session.subject, session=session)
    participant.set_data("Áďa", "Smyšlený", date(2010, 3, 2), injury="vyvrtnutý malíček")
    participant.save()
    session.note = booking._session_note(request, participant)
    session.save()


@pytest.fixture
def adam(lab, settings, tmp_path):  # noqa: F811
    """Klient z importu se jménem, vydanou zprávou se jménem a poznámkami, kde je jméno napsané."""
    settings.MEDIA_ROOT = tmp_path
    nahraj(lab, soubor(radky(ADAM, 34, 35)))
    nahraj(lab, soubor(radky(PETR, 36, 37), name="petr.xlsx"))
    subject = next(s for s in Subject.objects.all() if s.display_for(lab["user"]) == "Adam Smyšlený")
    session = TestSession.objects.get(subject=subject)
    _objednavka(lab, session)
    report = (Report.objects.filter(session=session).first()
              or reports.build_draft(session, user=lab["user"]))
    s = Stranka(lab["client"], report)
    s.uprav("formular", pole="custom_note", custom_note="Adame, jen tak dál & výš.\nTěšíme se.")
    s.uprav("formular", pole="show_name", show_name="1")
    s.uprav("cast", klic=s.cast("Co jsme naměřili"), nadpis="Co jsme Adamovi naměřili")
    s.uprav("pridat", blok="text", za=s.cast("Co jsme Adamovi naměřili"),
            **{"v-nadpis": "Pro Smyšleného", "v-text": "Trenér Adama Smyšleného chválí."})
    report.refresh_from_db()
    return subject, session, report


def test_po_vymazu_neni_jmeno_nikde(lab, adam):  # noqa: F811
    subject, session, report = adam
    services_user = lab["user"]
    released = reports.release(report, user=services_user)
    ReportDelivery.objects.create(report=released, recipient="Adam Smyšlený",
                                  delivered_by=services_user, delivered_at=timezone.now())
    Goal.objects.create(subject=subject, note="domluveno s Adamem", target_value=40,
                        metric_id=session.protocol_runs.first().trials.first()
                        .measurements.first().metric_id)
    assert "Adam Smyšlený" in released.rendered_html and "Adame, jen tak dál" in released.rendered_html
    cisla = [m.value for m in _hodnoty(subject)]
    mista = kde_je("smyslen", "adam")
    assert {"reports.Report.rendered_html", "reports.Report.rendered_web", "core.AuditLog.detail",
            "measurements.TestSession.note", "subjects.Goal.note"} <= set(mista)

    page = _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {
        "akce": "anonymizovat", "potvrzeni": subject.code}, follow=True).content.decode()

    assert kde_je("smyslen", "adam", "vyvrtnuty malicek", "jana@", "hrat ligu") == []
    assert "jméno ve zprávách (1)" in page and "Smyšlen" not in page
    released.refresh_from_db()
    assert f">{subject.code} · " in released.rendered_html
    assert f"{subject.code}, jen tak dál &amp; výš." in released.rendered_html
    assert f"Trenér {subject.code} chválí." in released.rendered_web
    assert "Co jsme naměřili" not in released.rendered_html and "Těšíme se." in released.rendered_html
    assert [m.value for m in _hodnoty(subject)] == cisla
    session.refresh_from_db()
    assert session.note.startswith("Objednávka") and "(vymazáno)" in session.note
    # druhý klient zůstal, jak byl
    assert Subject.objects.exclude(pk=subject.pk).first().display_for(lab["user"]) == "Petr Pokusný"


def _hodnoty(subject):
    from apps.measurements.models import Measurement

    return Measurement.objects.filter(
        trial__protocol_run__session__subject=subject).order_by("pk")


def test_pdf_a_priloha_vydane_zpravy_se_vyrobi_bez_jmena(lab, adam):  # noqa: F811
    pytest.importorskip("weasyprint")
    from pypdf import PdfReader

    def text(file):
        data = io.BytesIO(file.open("rb").read())
        return " ".join(page.extract_text() for page in PdfReader(data).pages)

    subject, _, report = adam
    released = reports.release(report, user=lab["user"])
    name = released.pdf.name
    assert "Smyšlen" in text(released.pdf)
    assert "Smyšlen" in released.data_json.open().read().decode()
    _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {"akce": "anonymizovat",
                                                        "potvrzeni": subject.code})
    released = Report.objects.get(pk=released.pk)
    assert released.pdf.name == name                    # stará podoba na disku nezůstala
    assert "Smyšlen" not in text(released.pdf) and subject.code in text(released.pdf)
    data = json.loads(released.data_json.open().read())
    assert "myšlen" not in json.dumps(data, ensure_ascii=False) and data["sportovec"]["kod"] == subject.code


def test_drive_smazana_identita_zmizi_i_z_vydane_zpravy(lab, adam):  # noqa: F811
    """Koho anonymizovala starší verze (nebo smazaný záznam identity), stačí anonymizovat znovu."""
    from apps.subjects.models import SubjectIdentity

    subject, _, report = adam
    released = reports.release(report, user=lab["user"])
    SubjectIdentity.objects.filter(subject=subject).delete()
    from apps.booking.models import Participant

    Participant.objects.update(first_name_enc="", last_name_enc="", birth_date_enc="", injury_enc="")
    assert "Adam Smyšlený (" in released.rendered_html
    page = _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {
        "akce": "anonymizovat", "potvrzeni": subject.code}, follow=True).content.decode()
    released.refresh_from_db()
    assert "jméno ve zprávách (1)" in page
    assert "Adam Smyšlený (" not in released.rendered_html + released.rendered_web


def test_bez_weasyprint_stare_pdf_nezustane(lab, adam, monkeypatch):  # noqa: F811
    subject, _, report = adam
    released = reports.release(report, user=lab["user"])
    monkeypatch.setattr(reports, "render_pdf", lambda report: None)
    _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {"akce": "anonymizovat",
                                                        "potvrzeni": subject.code})
    released.refresh_from_db()
    assert not released.pdf and "Smyšlen" not in released.rendered_html


def test_tymova_zprava_po_vymazu(lab, adam):  # noqa: F811
    subject, session, _ = adam
    coach = User.objects.create(username="trener", organization=lab["org"], role=Role.COACH)
    from apps.subjects.models import Sharing

    for one in Subject.objects.all():
        Sharing.objects.create(subject=one, coach=coach, status=Sharing.Status.ACTIVE)
    battery = TestBattery.objects.create(organization=lab["org"], sport=subject.sport)
    battery.items.create(protocol=session.protocol_runs.first().protocol)
    report = team.build_draft(battery, coach, date_from=session.date, date_to=session.date,
                              user=lab["user"])
    report.custom_note = "Smyšlenému přidat sílu, Adam jiný."
    report.save()
    _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {"akce": "anonymizovat",
                                                        "potvrzeni": subject.code})
    report.refresh_from_db()
    assert report.custom_note == f"{subject.code} přidat sílu, Adam jiný."


def test_bez_sifrovaciho_klice_vymaz_nespadne(lab, adam, settings):  # noqa: F811
    from cryptography.fernet import Fernet

    subject = adam[0]
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()       # jméno nejde přečíst
    _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {"akce": "anonymizovat",
                                                        "potvrzeni": subject.code})
    subject.refresh_from_db()
    assert not subject.is_active and not hasattr(Subject.objects.get(pk=subject.pk), "identity")


# --- na nic se nezapomene ------------------------------------------------------------------------

# Textová pole u klienta, ve kterých jméno být nemůže, nebo je výmaz řeší jinde.
BEZ_JMENA = {
    "subjects.SubjectExternalId": {"value"},                                 # smaže se
    "subjects.SubjectIdentity": {"first_name_enc", "last_name_enc", "email_enc", "phone_enc",
                                 "birth_date_enc", "last_name_hash"},           # smaže se
    "subjects.AccountInvitation": {"token"},
    "subjects.Consent": {"document"},                                        # smaže se
    "external.ExternalExam": {"provider"},
    "genetics.GeneticSample": {"provider", "report_hash"},
    "genetics.GeneticClient": {"goal"},
    "genetics.Genotype": {"raw_enc", "value_enc"},
    "measurements.ProtocolRun": {"external_ref"},
    "measurements.Answer": {"choices"},
    "measurements.RawFile": {"file", "original_name", "content_hash", "device"},   # řekne hláška
    "ingest.ImportBatch": {"adapter", "summary", "error", "journal"},
    "ingest.StagedMeasurement": {"subject_hint", "subject_key",              # vyprázdní se
                                 "protocol_code", "metric_code", "run_key", "message"},
    "ingest.WatchedFile": {"name", "content_hash", "message"},                     # řekne hláška
    "rules.Finding": {"values", "text", "suppressed_reason"},                   # píše aplikace
    "reports.Report": {"rendered_html", "rendered_web", "snapshot", "pdf", "data_json",    # zvlášť
                       "disclaimer", "rules_version", "llm_model", "input_fingerprint", "readers",
                       "composition_source", "literature", "note_ai_model", "writing_model"},
    "reports.ModelTrial": {"model", "problems", "error"},
    "reports.TeamReport": {"group_label", "composition_source", "llm_model", "disclaimer",
                           "snapshot"},                                 # jména doplní až pohled
}


def test_kazde_textove_pole_u_klienta_je_zarazene():
    known = {label: set(fields) for label, _, fields in erase.PLACES}
    known["reports.Report"] = set(erase.REPORT_FIELDS)
    known["reports.TeamReport"] = set(erase.TEAM_FIELDS)
    seen, missing = set(), {}

    def walk(model):
        for relation in model._meta.related_objects:
            related = relation.related_model
            label = related._meta.label
            if label in seen or related._meta.app_label == "admin":
                continue
            seen.add(label)
            text = {f.name for f in related._meta.concrete_fields
                    if isinstance(f, models.TextField | models.JSONField | models.FileField)
                    or (isinstance(f, models.CharField) and not f.choices and f.max_length > 40)}
            if left := text - known.get(label, set()) - BEZ_JMENA.get(label, set()):
                missing[label] = left
            walk(related)

    walk(Subject)
    assert missing == {}
    assert set(known) <= seen                        # a nic z tabulky už neexistuje


def test_audit_vi_co_se_smazalo(lab, adam):  # noqa: F811
    subject = adam[0]
    _spravce(lab).post(f"/klienti/{subject.pk}/akce/", {"akce": "anonymizovat",
                                                        "potvrzeni": subject.code})
    entry = AuditLog.objects.filter(action=AuditLog.Action.DELETE, subject_code=subject.code).latest("pk")
    assert any("zprávách" in item for item in entry.detail["anonymizace"])
    assert Audience.ATHLETE == "sportovec"
