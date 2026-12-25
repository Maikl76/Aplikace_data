"""
Úpravy zprávy diagnostikem (rozhodnutí 12/2026):

- chybné číslo se opravuje u zdroje – odkaz „opravit hodnotu“ ze zprávy, důvod
  opravy, v auditu původně → nově; koncept si nálezy přepočte, souhrn se označí
  „ze starších dat“,
- nález a doporučení z pravidla jde jen v této zprávě skrýt nebo přeformulovat
  (s důvodem); nové znění platí, dokud se nezmění původní; čísla se kontrolují,
- popis ukazatele a testu: vlastní znění jen tady (pro všechny v Popisech),
- ukazatel jde v této zprávě nezobrazit (s důvodem); data zůstávají,
- ve zprávě jen poznámka v patičce; seznam úprav na stránce zprávy, v auditu
  a v příloze; vydání úpravy zmrazí, nová verze je převezme.
"""

import json
from datetime import date

import pytest
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

from apps.core.models import AuditLog
from apps.measurements.models import Measurement
from apps.reports import adjust, narrative, period, services
from apps.reports.models import Audience, Report
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.test_zpravy_skladba import _draft
from tests.zpravy import podrobna

NALEZ_TEXT = "Výška výskoku 30,5 cm je pod 35,0 cm."
DOPORUCENI_TEXT = "Zařadit plyometrický trénink."


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _finding(report):
    return report.session.findings.select_related("rule").get()


def _key(report):
    return adjust.finding_key(_finding(report))


def _hide_finding(report, user, reason="Nález známý z ortopedického vyšetření."):
    finding = _finding(report)
    return adjust.save(report, kind=adjust.NALEZ, key=adjust.finding_key(finding),
                       action=adjust.SKRYT, original=finding.text, reason=reason,
                       label="Nízký výskok", user=user)


def _field(lab, trial):  # noqa: F811
    pm = lab["protocol"].protocol_metrics.get(metric=lab["skok"])
    return f"v|{pm.pk}||||" + f"|{trial}"


def test_skryty_nalez_zmizi_ze_zpravy_z_faktu_i_s_doporucenim(lab):  # noqa: F811
    report = _draft(lab)
    assert NALEZ_TEXT in services.render_html(report)
    _hide_finding(report, lab["user"])

    context = services.report_context(report)
    assert context["findings"] == [] and context["recommendations"] == []
    assert context["adjusted"]
    findings, facts = narrative.report_facts(report)
    assert facts["nalezy"] == [] and facts["doporuceni_z_pravidel"] == []
    # souhrn napsaný dřív nález ještě zmiňuje – je „ze starších dat“; sestavený znovu už ne
    assert services.summary_state(report) == services.SUMMARY_DATA
    services.rebuild_summary(report)
    html = services.render_html(report)
    assert NALEZ_TEXT not in html and DOPORUCENI_TEXT not in html
    # nenápadně v patičce krátké i podrobné zprávy
    assert "Části zprávy upravil diagnostik." in html
    assert "části zprávy upravil diagnostik" in services.render_html(podrobna(report))
    # nález v datech zůstal, jak ho vyrobilo pravidlo – skrytý je jen v této zprávě
    assert _finding(report).text == NALEZ_TEXT


def test_preformulovany_nalez_a_doporuceni_plati_jen_v_teto_zprave(lab):  # noqa: F811
    report = _draft(lab)
    key = _key(report)
    adjust.save(report, kind=adjust.NALEZ, key=key, action=adjust.PREPSAT,
                text="Výskok 30,5 cm zaostává za cílem 35 cm.", original=NALEZ_TEXT,
                reason="Srozumitelněji pro trenéra.", label="Nízký výskok", user=lab["user"])
    adjust.save(report, kind=adjust.DOPORUCENI, key=key, action=adjust.PREPSAT,
                text="Dvakrát týdně plyometrie.", original=DOPORUCENI_TEXT,
                reason="Konkrétnější doporučení.", label="doporučení", user=lab["user"])

    services.rebuild_summary(report)
    html = services.render_html(report)
    assert "Výskok 30,5 cm zaostává za cílem 35 cm." in html and NALEZ_TEXT not in html
    assert "Dvakrát týdně plyometrie." in html and DOPORUCENI_TEXT not in html
    _, facts = narrative.report_facts(report)
    assert facts["nalezy"][0]["text"] == "Výskok 30,5 cm zaostává za cílem 35 cm."
    assert facts["doporuceni_z_pravidel"] == ["Dvakrát týdně plyometrie."]
    listed = {(u["druh"], u["akce"]): u for u in adjust.overview(report)}
    nalez = listed[(adjust.NALEZ, adjust.PREPSAT)]
    assert nalez["puvodni"] == NALEZ_TEXT and nalez["uplatneno"]
    assert nalez["duvod"] == "Srozumitelněji pro trenéra."
    # jiná zpráva téhož dne (jiný čtenář) úpravu nemá
    other = services.build_draft(report.session, user=lab["user"], audience="sportovec")
    assert NALEZ_TEXT in services.render_html(other)


def test_oprava_hodnoty_ze_zpravy_prepocita_nalezy_a_oznaci_souhrn(lab):  # noqa: F811
    report = _draft(lab)
    assert services.summary_state(report) == ""
    run = report.session.protocol_runs.get()
    client = _client(lab["user"])
    url = reverse("run_entry", args=[run.pk])
    page = client.get(f"{url}?oprava={report.pk}&ukazatel=cmj_height")
    assert f"Oprava hodnoty ve zprávě {report.report_number}" in page.content.decode()

    response = client.post(url, {_field(lab, 1): "40,0", _field(lab, 2): "41,0",
                                 "oprava": report.pk, "duvod_opravy": "Překlep při opisu.",
                                 "zpet_na_zpravu": "1"})
    assert response.status_code == 302
    assert response["Location"] == reverse("report_compose", args=[report.pk])
    # koncept čte nálezy živě – po přepočtu nízký výskok není
    assert services.report_context(report)["findings"] == []
    assert services.summary_state(Report.objects.get(pk=report.pk)) == services.SUMMARY_DATA
    log = AuditLog.objects.filter(object_type="ProtocolRun", object_id=str(run.pk)).latest("pk")
    assert log.detail["duvod_opravy"] == "Překlep při opisu."
    assert log.detail["oprava_ze_zpravy"] == report.report_number
    assert {"co": "Výška výskoku, 1. pokus", "puvodne": "30", "nove": "40"} in log.detail["zmeny"]
    # souhrn sestavený znovu je zase aktuální
    services.rebuild_summary(Report.objects.get(pk=report.pk))
    assert services.summary_state(Report.objects.get(pk=report.pk)) == ""


def test_oprava_ze_zpravy_bez_duvodu_se_neulozi(lab):  # noqa: F811
    report = _draft(lab)
    run = report.session.protocol_runs.get()
    client = _client(lab["user"])
    response = client.post(reverse("run_entry", args=[run.pk]),
                           {_field(lab, 1): "40,0", "oprava": report.pk},
                           HTTP_HX_REQUEST="true")
    assert "uveďte důvod opravy" in response.content.decode()
    values = sorted(Measurement.objects.filter(trial__protocol_run=run, metric=lab["skok"])
                    .values_list("value", flat=True))
    assert values == [30.0, 31.0]
    # mimo opravu ze zprávy (běžné zadávání) důvod povinný není, změna se ale zapíše
    client.post(reverse("run_entry", args=[run.pk]), {_field(lab, 1): "30,2"})
    log = AuditLog.objects.filter(object_type="ProtocolRun", object_id=str(run.pk)).latest("pk")
    assert log.detail["zmeny"] == [{"co": "Výška výskoku, 1. pokus", "puvodne": "30",
                                    "nove": "30,2"}]


def test_preformulovani_neplati_po_zmene_puvodniho_zneni(lab):  # noqa: F811
    report = _draft(lab)
    adjust.save(report, kind=adjust.NALEZ, key=_key(report), action=adjust.PREPSAT,
                text="Výskok 30,5 cm je nízký.", original=NALEZ_TEXT, reason="Kratší znění.",
                label="Nízký výskok", user=lab["user"])
    # oprava hodnoty: pravidlo vydá nález s jiným číslem – staré číslo se nesmí ukázat
    Measurement.objects.filter(trial__protocol_run__session=report.session,
                               metric=lab["skok"], value=31.0).update(value=32.0)
    services.data_changed(report.session)
    html = services.render_html(report)
    assert "Výška výskoku 31,0 cm je pod 35,0 cm." in html
    assert "Výskok 30,5 cm je nízký." not in html
    (item,) = adjust.overview(report)
    assert not item["uplatneno"] and "změnilo" in item["proc"]


def test_skryty_ukazatel_zmizi_z_tabulek_faktu_a_postavy(lab):  # noqa: F811
    report = podrobna(_draft(lab))
    assert "Síla stisku" in services.render_html(report)
    _, facts = narrative.report_facts(report)
    assert any(a["metrika"] == "Síla stisku" for a in facts["asymetrie"])
    adjust.save(report, kind=adjust.UKAZATEL, key="grip", action=adjust.SKRYT,
                reason="Dynamometr byl ten den špatně kalibrovaný.", label="Síla stisku",
                user=lab["user"])

    context = services.report_context(report)
    assert all(r["metric"].code != "grip" for b in context["results"] for r in b["rows"])
    assert context["asymmetries"] == []
    services.rebuild_summary(report)
    assert "Síla stisku" not in services.render_html(report)
    _, facts = narrative.report_facts(report)
    assert facts["asymetrie"] == []
    # data zůstávají – pro analýzy, kartu klienta a další zprávy
    assert Measurement.objects.filter(metric=lab["stisk"]).count() == 4


def test_popis_ukazatele_a_testu_jen_v_teto_zprave(lab):  # noqa: F811
    lab["skok"].coach_text = "Výška výskoku ukazuje výbušnou sílu nohou."
    lab["skok"].save()
    lab["protocol"].athlete_text = "Klient skočí třikrát z podřepu."
    lab["protocol"].save()
    report = podrobna(_draft(lab, audience=Audience.COACH))
    composition = [dict(e) for e in report.composition]
    if not any(e["blok"] == "jak_test_probiha" for e in composition):
        composition.append({"id": "jt", "blok": "jak_test_probiha", "zap": True, "volby": {},
                            "duvod": ""})
    report.composition = composition
    report.save()
    adjust.save(report, kind=adjust.TEXT, key="cmj_height", action=adjust.PREPSAT,
                text="Jak vysoko vyskočíte – měřítko odrazu.",
                original="Výška výskoku ukazuje výbušnou sílu nohou.", user=lab["user"],
                label="Výška výskoku")
    adjust.save(report, kind=adjust.POPIS, key="cmj", action=adjust.PREPSAT,
                text="Tři skoky z podřepu, ruce v bok.",
                original="Klient skočí třikrát z podřepu.", user=lab["user"],
                label="Výskok z podřepu")
    html = services.render_html(report)
    assert "Jak vysoko vyskočíte – měřítko odrazu." in html
    assert "Tři skoky z podřepu, ruce v bok." in html
    assert "Klient skočí třikrát z podřepu." not in html
    # katalog (Popisy pro klienta) se nezměnil
    lab["skok"].refresh_from_db()
    assert lab["skok"].coach_text == "Výška výskoku ukazuje výbušnou sílu nohou."
    # změna popisu pro všechny: vlastní znění se neuplatní a zpráva ukáže nový popis
    lab["skok"].coach_text = "Nový popis z katalogu."
    lab["skok"].save()
    assert "Nový popis z katalogu." in services.render_html(report)
    text_item = next(u for u in adjust.overview(report) if u["druh"] == adjust.TEXT)
    assert not text_item["uplatneno"]


def test_vydani_zmrazi_upravy_priloha_a_nova_verze_je_prevezme(lab):  # noqa: F811
    report = _draft(lab)
    _hide_finding(report, lab["user"])
    services.rebuild_summary(report)
    released = services.release(report, user=lab["user"])
    assert released.snapshot["upravy"][0]["duvod"] == "Nález známý z ortopedického vyšetření."
    assert "Části zprávy upravil diagnostik." in released.rendered_html
    assert NALEZ_TEXT not in released.rendered_html
    data = json.loads(released.data_json.read())
    assert data["upravy"] == [{
        "druh": "nalez", "polozka": "Nízký výskok", "akce": "skryt",
        "puvodni": NALEZ_TEXT, "nove": "", "duvod": "Nález známý z ortopedického vyšetření.",
        "upravil": released.snapshot["upravy"][0]["kdo"],
        "kdy": released.snapshot["upravy"][0]["kdy"], "uplatneno": True}]
    with pytest.raises(adjust.AdjustError):
        adjust.revert(released, kind=adjust.NALEZ, key=_key(released))

    new = services.supersede(released, user=lab["user"])
    assert new.adjustments == released.adjustments
    assert services.report_context(new)["findings"] == []
    assert NALEZ_TEXT not in new.summary            # souhrn nové verze bez skrytého nálezu


def test_rezim_uprav_jen_v_nahledu_konceptu(lab):  # noqa: F811
    report = _draft(lab)
    client = _client(lab["user"])
    preview = reverse("report_preview", args=[report.pk])
    # krátká zpráva: upravit jde doporučení, popis i hodnota, skrýt ukazatel
    short = client.get(preview + "?upravy=1").content.decode()
    assert "druh=doporuceni" in short and "druh=ukazatel" in short and "opravit hodnotu" in short
    podrobna(report)
    edit = client.get(preview + "?upravy=1").content.decode()
    assert 'class="uprava"' in edit and "druh=nalez" in edit and "opravit hodnotu" in edit
    assert reverse("run_entry", args=[report.session.protocol_runs.get().pk]) in edit
    assert 'class="uprava"' not in client.get(preview).content.decode()
    assert 'class="uprava"' not in services.render_html(report)
    # kód pravidla u nálezu vidí jen laboratoř při úpravách – čtenář zprávy závažnost slovy
    import re

    assert re.search(r"závažnost, pravidlo \w+ v\d+\)", edit)
    plain = services.render_html(report)
    assert "závažnost)" in plain and not re.search(r", pravidlo \w+ v\d+\)", plain)
    compose = client.get(reverse("report_compose", args=[report.pk])).content.decode()
    assert "?upravy=1" in compose
    services.release(report, user=lab["user"])
    assert 'class="uprava"' not in client.get(preview + "?upravy=1").content.decode()


def test_stranka_upravy_chce_duvod_zapise_audit_a_jde_vratit(lab):  # noqa: F811
    report = _draft(lab)
    client = _client(lab["user"])
    url = reverse("report_adjust", args=[report.pk])
    key = _key(report)
    page = client.get(url, {"druh": "nalez", "klic": key}).content.decode()
    assert NALEZ_TEXT in page and "Opravit hodnotu" in page

    client.post(url, {"druh": "nalez", "klic": key, "akce": "ulozit", "co": "skryt",
                      "duvod": ""})
    assert Report.objects.get(pk=report.pk).adjustments == {}
    response = client.post(url, {"druh": "nalez", "klic": key, "akce": "ulozit", "co": "skryt",
                                 "duvod": "Nález známý z vyšetření."})
    assert response.status_code == 302
    report.refresh_from_db()
    assert report.adjustments[adjust.NALEZ][key]["duvod"] == "Nález známý z vyšetření."
    log = AuditLog.objects.filter(object_type="Report", detail__uprava="Nález z pravidla").get()
    assert log.detail["akce"] == "skryto" and log.detail["puvodni"] == NALEZ_TEXT
    # přehled úprav je u částí zprávy – skrytý nález v náhledu není, vrátit ho jde odtud
    parts = reverse("report_compose", args=[report.pk])
    page = client.get(parts).content.decode()
    assert "Co je v téhle zprávě upravené (1)" in page and "Nález známý z vyšetření." in page
    link = page.split('id="upravy-zpravy"')[1].split('href="')[1].split('"')[0]
    assert "Vrátit původní znění" in client.get(link.replace("&amp;", "&")).content.decode()

    response = client.post(url, {"druh": "nalez", "klic": key, "akce": "vratit"})
    assert response["Location"] == parts
    assert Report.objects.get(pk=report.pk).adjustments == {}
    assert AuditLog.objects.filter(detail__uprava_vracena="Nález z pravidla").exists()


def test_cislo_v_novem_zneni_se_ohlasi(lab):  # noqa: F811
    report = _draft(lab)
    client = _client(lab["user"])
    url = reverse("report_adjust", args=[report.pk])
    key = _key(report)
    response = client.post(url, {"druh": "nalez", "klic": key, "akce": "ulozit",
                                 "co": "prepsat", "text": "Výskok 27 cm je nízký.",
                                 "duvod": "Kratší znění."})
    texts = [str(m) for m in get_messages(response.wsgi_request)]
    assert any("27" in t and "nejsou ve výsledcích" in t for t in texts)
    response = _client(lab["user"]).post(url, {"druh": "nalez", "klic": key, "akce": "ulozit",
                                               "co": "prepsat",
                                               "text": "Výskok 30,5 cm je pod 35,0 cm.",
                                               "duvod": "Kratší znění."})
    assert not any("nejsou ve výsledcích" in str(m)
                   for m in get_messages(response.wsgi_request))


def test_souhrn_ze_starsich_dat_po_uprave(lab):  # noqa: F811
    report = _draft(lab)
    assert report.summary_facts and NALEZ_TEXT in report.summary
    _hide_finding(report, lab["user"])
    assert services.summary_state(report) == services.SUMMARY_DATA
    detail = _client(lab["user"]).get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Od napsání textu se změnily výsledky." in detail and "sestavit znovu" in detail
    services.rebuild_summary(report)
    report.refresh_from_db()
    assert services.summary_state(report) == "" and NALEZ_TEXT not in report.summary


def test_souhrn_za_obdobi_skryty_ukazatel(lab):  # noqa: F811
    mereni(lab, date(2026, 1, 10), [38.0, 39.0], stisk=(40.0, 44.0))
    mereni(lab, date(2026, 3, 1), [40.0, 41.0], stisk=(41.0, 45.0))
    report = period.build_draft(lab["subject"], date_from=date(2026, 1, 1),
                                date_to=date(2026, 6, 30), user=lab["user"])
    assert "Výška výskoku" in services.render_html(report)
    assert report.summary_facts
    adjust.save(report, kind=adjust.UKAZATEL, key="cmj_height", action=adjust.SKRYT,
                reason="Výskok v období měřen jinou plošinou.", label="Výška výskoku",
                user=lab["user"])
    assert all(m["metrika"] != "Výška výskoku"
               for m in period.facts(report).get("klicove_ukazatele", []))
    assert services.summary_state(report) == services.SUMMARY_DATA
    context = services.report_context(report)
    assert all(r["metric"].code != "cmj_height" for r in context["overview"])
    assert all(t["metric"].code != "cmj_height" for t in context["trends"])
    # souhrn sestavený znovu už o skrytém ukazateli nepíše – nikde ve zprávě není
    services.rebuild_summary(report)
    assert "Výška výskoku" not in services.render_html(Report.objects.get(pk=report.pk))


def test_nezmenena_hodnota_z_mrizky_se_neprepise_ani_nepocita_jako_oprava(lab):  # noqa: F811
    """Mřížka ukazuje hodnotu zaokrouhlenou – uložit ji znovu nesmí přesnou hodnotu přepsat."""
    report = _draft(lab)
    run = report.session.protocol_runs.get()
    Measurement.objects.filter(trial__protocol_run=run, metric=lab["skok"],
                               trial__number=2).update(value=31.04)
    client = _client(lab["user"])
    client.post(reverse("run_entry", args=[run.pk]),
                {_field(lab, 1): "30,0", _field(lab, 2): "31,0"})
    assert Measurement.objects.get(trial__protocol_run=run, metric=lab["skok"],
                                   trial__number=2).value == 31.04
    log = AuditLog.objects.filter(object_type="ProtocolRun", object_id=str(run.pk)).latest("pk")
    assert "zmeny" not in log.detail and log.detail["hodnot"] == 2

