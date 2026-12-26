"""
Zprávy: jedna práce pro všechny čtenáře (docs/zpravy.md).

- koncept je jeden; při vydání dostane klient, trenér a lékař každý svou zprávu, buď
  všichni, nebo nikdo,
- kdo už z téhož dne zprávu má, dostane novou verzi – nikdy dvě platné z jednoho měření,
- v textu, který čte i trenér, nesmí být genetika,
- doporučení se vybírá z nabídky; co je odškrtnuté, ve zprávě není a jde to vrátit,
- oprava převezme texty, doporučení i čtenáře; starý koncept dostane krátkou podobu a co
  napsal člověk, zůstane.
"""

from datetime import date
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.core import access
from apps.core.models import AuditLog, Role, User
from apps.measurements.models import Measurement
from apps.reports import adjust, advice, blocks, narrative, readers, services
from apps.reports.models import Audience, Report
from apps.subjects.models import Consent, Sharing
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.test_zpravy_skladba import _draft
from tests.zpravy import Stranka, formular, podrobna

VSICHNI = [Audience.ATHLETE.value, Audience.COACH.value, Audience.CLINICIAN.value]
DOPORUCENI = "Zařadit plyometrický trénink."


@pytest.fixture
def client(lab):  # noqa: F811
    access.grant(lab["user"], reports_release=True)
    client = Client()
    client.force_login(lab["user"])
    return client


def _share(lab, *, consent=False):  # noqa: F811
    coach = User.objects.create(username="trener", first_name="Petr", last_name="Kouč",
                                organization=lab["org"], role=Role.COACH)
    Sharing.objects.create(subject=lab["subject"], coach=coach, status=Sharing.Status.ACTIVE)
    if consent:
        Consent.objects.create(subject=lab["subject"], scope=Consent.Scope.REPORT_HANDOVER,
                               granted_on=date(2026, 1, 1))
    return coach


def _release(client, report, **pole):
    return client.post(reverse("report_release", args=[report.pk]),
                       formular(report, **pole), follow=True)


def _hlasky(response) -> str:
    return " | ".join(str(m) for m in response.context["messages"])


# --- komu -------------------------------------------------------------------------------

def test_predvybrani_podle_sdileni_a_souhlasu(lab, client):  # noqa: F811
    report = _draft(lab)
    assert readers.chosen(report) == ["sportovec"]
    _share(lab)
    assert readers.chosen(report) == ["sportovec", "trener"]
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    rows = {v: page.split(f'data-ctenar-radek="{v}"')[1].split("</label>")[0] for v in VSICHNI}
    assert "checked" in rows["sportovec"] and "checked" in rows["trener"]
    assert "Petr Kouč" in rows["trener"]
    assert "disabled" in rows["lekar"] and "doplnit souhlas" in rows["lekar"]
    # uložený výběr platí místo výchozího; pořadí je vždy klient, trenér, lékař
    client.post(reverse("report_detail", args=[report.pk]), formular(report, komu=["trener"]))
    report.refresh_from_db()
    assert readers.chosen(report) == ["trener"]


def test_jedno_vydani_vsem_zaskrtnutym(lab, client):  # noqa: F811
    _share(lab, consent=True)
    report = _draft(lab)
    page = _release(client, report, komu=VSICHNI, summary="Výskok 30,5 cm je málo.")
    found = {r.audience: r for r in Report.objects.all()}
    assert set(found) == set(VSICHNI)
    assert all(r.status == Report.Status.RELEASED for r in found.values())
    assert len({r.report_number for r in found.values()}) == 3
    # společný text a doporučení, vlastní podoba, název i živá verze
    assert {r.summary for r in found.values()} == {"Výskok 30,5 cm je málo."}
    assert all(DOPORUCENI in r.rendered_html for r in found.values())
    assert "Hodnoty v tabulce" in found["trener"].rendered_html
    assert "Hodnoty v tabulce" not in found["sportovec"].rendered_html
    assert "Výsledky testů</h2>" in found["lekar"].rendered_html
    assert "pro trenéra" in found["trener"].title and "pro lékaře" in found["lekar"].title
    assert all(r.readers == VSICHNI for r in found.values())
    text = _hlasky(page)
    assert "zpráva je vydaná (klient" in text and "trenér" in text and "lékař" in text
    assert AuditLog.objects.filter(action=AuditLog.Action.RELEASE).count() == 3
    # stránka vydané zprávy ukáže všechny
    page = client.get(reverse("report_detail", args=[found["trener"].pk])).content.decode()
    assert page.count("data-vydana=") == 3


def test_vydani_je_vsem_nebo_nikomu(lab, client, monkeypatch):  # noqa: F811
    _share(lab, consent=True)
    report = _draft(lab)
    real = services.release

    def fails_for_doctor(item, *, user):
        if item.audience == Audience.CLINICIAN:
            raise services.ReportError("Zkouška výpadku.")
        return real(item, user=user)

    monkeypatch.setattr(services, "release", fails_for_doctor)
    page = _release(client, report, komu=VSICHNI)
    assert "Zkouška výpadku." in _hlasky(page)
    report.refresh_from_db()
    assert report.status == Report.Status.DRAFT and Report.objects.count() == 1


def test_bez_ctenare_a_lekar_bez_souhlasu(lab, client):  # noqa: F811
    report = _draft(lab)
    with pytest.raises(services.ReportError, match="Vyberte, komu"):
        readers.release(report, [], user=lab["user"])
    page = _release(client, report, komu=["sportovec", "lekar"])
    assert "jen se souhlasem klienta" in _hlasky(page)
    assert not Report.objects.exclude(status=Report.Status.DRAFT).exists()


def test_jen_trener_kdyz_je_klient_odskrtnuty(lab, client):  # noqa: F811
    _share(lab)
    report = _draft(lab)
    _release(client, report, komu=["trener"])
    report.refresh_from_db()
    assert Report.objects.count() == 1 and report.audience == Audience.COACH
    assert report.title.endswith("pro trenéra") and "Hodnoty v tabulce" in report.rendered_html


def test_genetika_v_textu_trenera_zastavi(lab, client):  # noqa: F811
    _share(lab)
    report = _draft(lab)
    page = _release(client, report, custom_note="Podle genetiky má smysl kofein.")
    text = _hlasky(page)
    assert "zmiňuje genetiku" in text and "genetiky" in text
    report.refresh_from_db()
    # nic se neztratilo, jen se nevydalo; klientovi samotnému ano
    assert report.is_editable and report.custom_note == "Podle genetiky má smysl kofein."
    _release(client, report, komu=["sportovec"])
    report.refresh_from_db()
    assert report.status == Report.Status.RELEASED


@pytest.mark.parametrize("text, hits", [
    ("Genotyp CT ukazuje sílu.", ["Genotyp"]), ("Alela C, gen ACTN3.", ["Alela", "gen"]),
    ("Test DNA z dubna.", ["DNA"]),
    ("Obecně platí, že agenda a regenerace souvisí. Generální zkouška.", []),
    ("Gentleman i legenda.", [])])
def test_co_se_pozna_jako_genetika(lab, text, hits):  # noqa: F811
    report = _draft(lab)
    report.summary = text
    assert readers.genetics_in_text(report) == hits


# --- nová verze ---------------------------------------------------------------------------

def test_oprava_prevezme_texty_doporuceni_i_ctenare(lab, client):  # noqa: F811
    _share(lab)
    report = _draft(lab)
    _release(client, report, summary="Moje znění.", custom_note="Příště i stisk.", rada=[])
    first = {r.audience: r for r in Report.objects.all()}
    client.post(reverse("report_supersede", args=[first["sportovec"].pk]))
    draft = Report.objects.get(status=Report.Status.DRAFT)
    assert draft.summary == "Moje znění." and draft.custom_note == "Příště i stisk."
    assert draft.readers == ["sportovec", "trener"] and draft.version == 2
    # odškrtnuté doporučení z pravidla zůstává odškrtnuté
    assert DOPORUCENI not in services.render_html(draft)
    _release(client, draft, summary="Moje znění, opravené.")
    for audience, old in first.items():
        old.refresh_from_db()
        assert old.status == Report.Status.SUPERSEDED, audience
        assert "opravené" not in old.rendered_html
    valid = Report.objects.filter(status=Report.Status.RELEASED)
    assert {r.audience for r in valid} == {"sportovec", "trener"}
    assert {r.version for r in valid} == {2}


def test_dalsi_ctenar_a_nikdy_dve_platne_zpravy(lab, client):  # noqa: F811
    report = _draft(lab)
    _release(client, report)
    client.post(reverse("report_supersede", args=[report.pk]))
    draft = Report.objects.get(status=Report.Status.DRAFT)
    _release(client, draft, komu=["sportovec", "trener"])
    valid = Report.objects.filter(status=Report.Status.RELEASED)
    assert sorted(r.audience for r in valid) == ["sportovec", "trener"]
    # koncept, který nevznikl jako oprava, vydanou zprávu téhož čtenáře taky nahradí
    other = services.build_draft(report.session, user=lab["user"])
    readers.release(other, ["sportovec"], user=lab["user"])
    valid = Report.objects.filter(status=Report.Status.RELEASED, audience="sportovec")
    assert valid.get().pk == other.pk and other.version == 3


# --- doporučení ----------------------------------------------------------------------------

def test_odskrtnute_doporuceni_z_pravidla_jde_vratit(lab, client):  # noqa: F811
    report = _draft(lab)
    url = reverse("report_detail", args=[report.pk])
    client.post(url, formular(report, rada=[], custom_note="Vlastní rada."))
    report.refresh_from_db()
    html = services.render_html(report)
    assert DOPORUCENI not in html and "Vlastní rada." in html
    (row,) = adjust.overview(report)
    assert row["duvod"] == adjust.NOT_CHOSEN and row["akce"] == adjust.SKRYT
    # odškrtnutí není „úprava zprávy“ – v patičce se neuvádí a mezi úpravami části není
    assert adjust.by_hand(report) == [] and "upravil diagnostik" not in html
    offer = advice.offers(report, services.report_context(report))
    assert [o["on"] for o in offer if o["zdroj"] == advice.RULE] == [False]
    client.post(url, formular(report, rada=[o["klic"] for o in offer]))
    report.refresh_from_db()
    assert DOPORUCENI in services.render_html(report) and adjust.overview(report) == []


def test_vlastni_doporuceni_po_radcich_a_prazdna_zprava(lab):  # noqa: F811
    report = _draft(lab, finding=False)
    context = services.report_context(report)
    assert advice.is_empty(report, context)
    report.custom_note = "\n – Protahovat lýtka\n\n• Přidat odrazy \n"
    assert advice.own_lines(report.custom_note) == ["Protahovat lýtka", "Přidat odrazy"]
    assert not advice.is_empty(report, services.report_context(report))
    assert advice.from_model("Návrh:\n1. věta bez odrážky je tu taky dost dlouhá") == [
        "1. věta bez odrážky je tu taky dost dlouhá"]


def test_z_minule_zpravy_se_nenabidne_krok_souvislosti_s_genetikou(lab):  # noqa: F811
    """Další krok souvislosti s genetikou měl klient ve vlastní části; do společného textu nepatří."""
    old = SimpleNamespace(pk=7, snapshot={"connections": [
        {"genetika": True, "doporuceni": "Omezit kofein."},
        {"genetika": False, "doporuceni": "Zařadit sprinty."}]})
    context = {"previous_recommendations": {"report": old, "rows": [
        {"text": "Omezit kofein.", "label": "Plnilo se"},
        {"text": "Zařadit sprinty.", "label": "Neplnilo se"}]}}
    offers = [o for o in advice.offers(_draft(lab), context) if o["zdroj"] == advice.PREVIOUS]
    assert [(o["text"], o["proc"], o["on"]) for o in offers] == [
        ("Zařadit sprinty.", "neplnilo se", False)]


def test_drive_vydana_zprava_nedostane_nic_navic(lab):  # noqa: F811
    """Zpráva vydaná před nabídkou doporučení (advice = null) priority sportu nepřevezme."""
    report = _draft(lab)
    context = {"sport_profile": {"parts": {"priority": ["Maximální síla: těžké dřepy."]}}}
    assert advice.chosen(report, context) == [
        {"klic": "priorita:maximální síla", "text": "Maximální síla: těžké dřepy.",
         "zdroj": advice.PRIORITY}]
    report.status = Report.Status.RELEASED
    assert report.advice is None and advice.chosen(report, context) == []


# --- koncepty z doby před společným textem ---------------------------------------------------

def _old(report, **zmeny):
    """Koncept, jaký byl před aktualizací: dlouhá skladba a text, bez otisku (migrace 0024)."""
    values = {"composition": blocks.default_composition(), "summary": "Dlouhý souhrn. " * 60,
              "composition_source": blocks.OLD_DEFAULT_SOURCE, "summary_skladba": "",
              "summary_facts": "", **zmeny}
    values.setdefault("summary_generated", values["summary"])
    Report.objects.filter(pk=report.pk).update(**values)
    report.refresh_from_db()
    return report


def test_stary_koncept_dostane_kratkou_podobu(lab, client):  # noqa: F811
    report = _old(_draft(lab))
    page = client.get(reverse("report_detail", args=[report.pk]))
    report.refresh_from_db()
    assert "byla rozepsaná před aktualizací" in _hlasky(page)
    assert report.composition == blocks.default_composition(audience="sportovec")
    assert report.summary.split("\n")[:2] == [
        "Výška výskoku 30,5 cm je pod 35,0 cm.",
        "Zhoršení proti minulému měření: výška výskoku −8 cm."]
    assert len(report.summary.split()) < 40
    # dřívější text se neztratil a podruhé se nic nemění
    assert "Dlouhý souhrn." in page.content.decode().split("<details data-historie")[1]
    again = client.get(reverse("report_detail", args=[report.pk]))
    assert "před aktualizací" not in _hlasky(again)
    assert "data-stary-text" not in again.content.decode()


def test_ve_starem_konceptu_zustane_co_napsal_clovek(lab, client):  # noqa: F811
    own = blocks.default_composition()
    next(e for e in own if e["blok"] == "vyvoj")["zap"] = False
    report = _old(_draft(lab), summary="Psáno ručně.", summary_generated="Stroj.",
                  summary_edited=True, composition=own,
                  composition_source="šablona Tenis – pro klienta")
    page = client.get(reverse("report_detail", args=[report.pk]))
    report.refresh_from_db()
    assert report.summary == "Psáno ručně." and report.composition == own
    assert "data-stary-text" not in page.content.decode()      # žádné falešné upozornění


def test_stary_koncept_se_otevre_i_kdyz_text_nejde_sestavit(lab, client, monkeypatch):  # noqa: F811
    report = _old(_draft(lab))
    monkeypatch.setattr(services.narrative, "verify_numbers", lambda *a, **k: ["99"])
    page = client.get(reverse("report_detail", args=[report.pk]))
    report.refresh_from_db()
    assert page.status_code == 200 and report.summary.startswith("Dlouhý souhrn.")
    assert blocks.is_short(report.composition) and report.summary_skladba   # podruhé už ne


def test_neprojity_navrh_modelu_se_vrati_do_nabidky(lab, client):  # noqa: F811
    report = _old(_draft(lab), custom_note="• Posílit lýtka.\n• Přidat odrazy.",
                  note_ai_model="gemma", note_pending_review=True)
    client.get(reverse("report_detail", args=[report.pk]))
    report.refresh_from_db()
    assert report.custom_note == "" and not report.note_pending_review
    assert report.advice_offer == {"model": "gemma",
                                   "texty": ["Posílit lýtka.", "Přidat odrazy."]}


def test_dalsi_stare_koncepty_nahradi_spolecna_zprava(lab, client):  # noqa: F811
    _share(lab)
    report = _draft(lab)
    old = _old(services.build_draft(report.session, user=lab["user"], audience=Audience.COACH),
               summary="Text jen pro trenéra.")
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Rozepsaný koncept pro trenéra" in page and "Text jen pro trenéra." in page
    _release(client, report)
    assert not Report.objects.filter(pk=old.pk).exists()
    assert sorted(Report.objects.values_list("audience", flat=True)) == ["sportovec", "trener"]
    # den kvůli tomu není odložený
    report.session.refresh_from_db()
    assert not report.session.draft_deleted


def test_stary_koncept_pro_lekare_jde_svemu_ctenari(lab):  # noqa: F811
    report = _draft(lab, audience=Audience.CLINICIAN)
    assert readers.chosen(report) == ["sportovec", "lekar"]
    released = services.build_draft(report.session, user=lab["user"])
    services.release(released, user=lab["user"])
    assert readers.chosen(report) == ["lekar"]          # klient už zprávu z toho dne má


# --- model píše na pozadí ---------------------------------------------------------------------

def test_model_neprepise_co_mezitim_napsal_clovek(lab, monkeypatch):  # noqa: F811
    """Do textu se smí psát hned. Co model dopíše potom, zůstane jen v historii zprávy."""
    report = _draft(lab)

    def write(text=None):
        def compose(*args, **kwargs):
            if text:                       # diagnostik uložil svůj text, zatímco model psal
                Report.objects.filter(pk=report.pk).update(summary=text, summary_edited=True)
            return narrative.Composition(text="Text od modelu.", source="gemma", facts={})
        monkeypatch.setattr(narrative, "compose_report", compose)
        Report.objects.filter(pk=report.pk).update(writing=Report.Writing.RUNNING)
        services.write_summary(report.pk, None, rewrite=False)
        report.refresh_from_db()

    write("Moje věta.")
    assert report.summary == "Moje věta." and report.writing == Report.Writing.NONE
    assert report.model_trials.get().text == "Text od modelu."
    # když nikdo nepsal, text od modelu platí
    write()
    assert report.summary == "Text od modelu." and report.llm_model == "gemma"


# --- práva a podoba -------------------------------------------------------------------------

def test_kdo_nesmi_vydavat_ulozi_a_pokracuje(lab):  # noqa: F811
    assert not access.can(lab["user"], "reports_release")
    User.objects.create(username="metodik", first_name="Eva", last_name="Vydavatelka",
                        organization=lab["org"], role=Role.METHODOLOGIST)
    report = _draft(lab)
    client = Client()
    client.force_login(lab["user"])
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    form = page.split('id="zprava"')[1].split("</form>")[0]
    assert "data-vydat" not in form and "Hotovo" in form and "Eva Vydavatelka" in form
    assert client.post(reverse("report_release", args=[report.pk]),
                       formular(report)).status_code == 403
    # Hotovo: zpráva je uložená a čeká v seznamu na toho, kdo vydává
    response = client.post(reverse("report_detail", args=[report.pk]),
                           formular(report, summary="Uloženo.", akce="pozdeji"))
    assert response.url == reverse("report_list")
    report.refresh_from_db()
    assert report.summary == "Uloženo." and report.is_editable


def test_podrobna_zprava_i_pro_klienta_a_trenera(lab, client):  # noqa: F811
    _share(lab)
    report = _draft(lab)
    _release(client, report, podrobna="1")
    for r in Report.objects.all():
        assert "Výsledky testů</h2>" in r.rendered_html, r.audience
        assert r.composition_source == readers.DETAILED
    # nová verze podobu drží a odškrtnutím se vrátí krátká
    client.post(reverse("report_supersede", args=[report.pk]))
    draft = Report.objects.get(status=Report.Status.DRAFT)
    assert readers.is_detailed(draft)
    form = formular(draft)
    del form["podrobna"]
    client.post(reverse("report_detail", args=[draft.pk]), form)
    draft.refresh_from_db()
    assert not readers.is_detailed(draft) and draft.reader_compositions == {}
    assert blocks.is_short(readers.composition(draft, "trener")[0])


def test_nahled_kazdeho_ctenare_pred_vydanim(lab, client):  # noqa: F811
    report = _draft(lab)
    url = reverse("report_preview", args=[report.pk])
    athlete = client.get(url + "?ramec=1&pro=sportovec&zive=1").content.decode()
    assert "data-ziva-zprava" in athlete and "nav-link" not in athlete
    coach = client.get(url + "?ramec=1&pro=trener&zive=1").content.decode()
    assert "Hodnoty v tabulce" in coach and "Hodnoty v tabulce" not in athlete
    doctor = client.get(url + "?ramec=1&pro=lekar").content.decode()
    assert "Výsledky testů</h2>" in doctor
    # náhled nic neuloží a koncept zůstane jeden
    assert Report.objects.count() == 1


def test_zmena_hodnot_po_napsani_textu(lab, client):  # noqa: F811
    report = _draft(lab)
    Measurement.objects.filter(trial__protocol_run__session=report.session,
                               metric=lab["skok"]).update(value=33.0)
    services.data_changed(report.session)
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Od napsání textu se změnily výsledky." in page
    stav = Stranka(client, report).uprav("sestavit")
    assert "33,0" in stav["summary"] and services.summary_state(report) == ""
    assert "Od napsání textu" not in stav["upozorneni"]
    podrobna(report)
    assert services.summary_state(report) == ""


def test_kdo_vydava_ten_i_pripravuje(lab):  # noqa: F811
    """Vydání ukládá text na stránce – účet s vydáváním proto smí zprávu i upravit."""
    user = lab["user"]
    access.grant(user, reports_release=True, reports_draft=False)
    user = User.objects.get(pk=user.pk)
    assert access.can(user, "reports_draft") and access.can(user, "reports_release")
    client = Client()
    client.force_login(user)
    report = _draft(lab)
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "data-vydat" in page and "data-jen-cteni" not in page
    page = _release(client, report, summary="Text od toho, kdo vydává.")
    report.refresh_from_db()
    assert report.status == Report.Status.RELEASED
    assert report.summary == "Text od toho, kdo vydává."
    # jedna hláška o vydání; bez knihovny na PDF se na to stránka po každém vydání nestěžuje
    assert _hlasky(page).count("zpráva je vydaná") == 1 and "PDF" not in _hlasky(page)


def test_zahozeni_rozepsane_opravy(lab, client):  # noqa: F811
    report = _draft(lab)
    _release(client, report)
    client.post(reverse("report_supersede", args=[report.pk]))
    draft = Report.objects.get(status=Report.Status.DRAFT)
    page = client.get(reverse("report_detail", args=[draft.pk])).content.decode()
    # den se zprávou se neodkládá, zahodí se jen oprava
    assert "data-zahodit" in page and "data-odlozit" not in page
    response = client.post(reverse("report_delete", args=[draft.pk]))
    assert response.url == reverse("report_detail", args=[report.pk])
    report.refresh_from_db()
    report.session.refresh_from_db()
    assert report.status == Report.Status.RELEASED and not report.session.draft_deleted
    # koncept, který opravou není, jde naopak odložit i s dnem
    client.post(reverse("report_withdraw", args=[report.pk]), {"duvod": "záměna klienta"})
    other = services.build_draft(report.session, user=lab["user"])
    page = client.get(reverse("report_detail", args=[other.pk])).content.decode()
    assert "data-odlozit" in page and "data-zahodit" not in page


def test_podrobna_podoba_se_ulozi_zaskrtnutim_a_upravene_casti_ji_nezrusi(lab, client):  # noqa: F811
    report = _draft(lab)
    page = Stranka(client, report)
    assert page.uprav("formular", pole="podrobna", podrobna="1")["podrobna"]
    for who in ("sportovec", "trener"):
        assert "Vývoj v čase" in page.zprava(pro=who)
    # skrytá část podrobnou podobu nezmění; další uložení úpravu nepřepíše
    page.uprav("cast-skryt", klic=page.cast("Vývoj v čase"))
    assert page.uprav("formular", pole="podrobna", podrobna="1")["podrobna"]
    assert "Vývoj v čase</h2>" not in page.zprava(upravy=False)
    assert not page.uprav("formular", pole="podrobna", podrobna="0")["podrobna"]
    assert "Výsledky testů" not in page.zprava()
    # lékař má podrobnou vždy, i s úpravou
    assert set(report.reader_compositions) == {"lekar"}
    page.uprav("zpet")
    assert readers.is_detailed(report) and "Vývoj v čase</h2>" not in page.zprava(upravy=False)
