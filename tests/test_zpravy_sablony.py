"""
Šablony zpráv – výchozí skladba pro sport (nebo obecně) a čtenáře:

- koncept vznikne podle šablony sportu, jinak obecné, jinak výchozí skladby,
- šablonu sportu upraví metodik sportu, obecnou jen účet se všemi sporty,
- šablona nálezy ani doporučení z pravidel neskryje (to jde jen u zprávy),
- předvolby, smazání, „vrátit skladbu ze šablony“ u zprávy,
- šablony se přenášejí s nastavením, náhled ukáže poslední testovací den.
"""

from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.catalog import transfer
from apps.catalog.battery_views import sport_delete_plan
from apps.catalog.models import Direction, MetricDef, Protocol, ProtocolMetric, TestFamily
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import blocks, services
from apps.reports.models import Audience, ReportTemplate
from apps.subjects.models import Sex, Sport, Subject


@pytest.fixture
def lab(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    hokej = Sport.objects.create(organization=org, name="Hokej", code="hokej")
    metric = MetricDef.objects.create(code="cmj_height", name="Výška výskoku", unit="cm",
                                      family=TestFamily.FORCE_PLATE, decimals=1, mdc=2.0,
                                      direction=Direction.HIGHER)
    protocol = Protocol.objects.create(code="cmj", name="Výskok", family=TestFamily.FORCE_PLATE)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    subjects = {}
    for code, sport in (("FTVS-0001", florbal), ("FTVS-0002", hokej)):
        subjects[sport.code] = Subject.objects.create(organization=org, code=code, sport=sport,
                                                      sex=Sex.FEMALE, birth_year=2000)
    return {"org": org, "florbal": florbal, "hokej": hokej, "metric": metric,
            "protocol": protocol, "subjects": subjects}


def _session(data, sport_code, value=40.0, day=date(2026, 3, 1)):
    session = TestSession.objects.create(organization=data["org"],
                                         subject=data["subjects"][sport_code], date=day)
    run = ProtocolRun.objects.create(session=session, protocol=data["protocol"])
    trial = Trial.objects.create(protocol_run=run, number=1)
    Measurement.objects.create(trial=trial, metric=data["metric"], value=value)
    return session


def _user(data, username, role, sports=None, **grant):
    user = User.objects.create(username=username, organization=data["org"], role=role,
                               first_name="Eva", last_name="Metodická",
                               is_staff=role == Role.ADMIN)
    if grant or sports is not None:
        acc = access.grant(user, configured=True, **grant)
        if sports is not None:
            acc.sports.set(sports)
        access.forget(user)
    client = Client()
    client.force_login(user)
    return user, client


def _url(audience, sport=None, kind=blocks.TESTING):
    return reverse("report_template_edit", args=[kind, audience, sport.pk if sport else "vse"])


def _post(composition, **extra):
    data = {"akce": "ulozit", "radek": [e["id"] for e in composition]}
    for e in composition:
        data[f"{e['id']}-blok"] = e["blok"]
        if e["zap"]:
            data[f"{e['id']}-zap"] = "1"
        for key, value in e["volby"].items():
            if isinstance(value, bool):
                if value:
                    data[f"{e['id']}-{key}"] = "1"
            else:
                data[f"{e['id']}-{key}"] = str(value)
    data.update(extra)
    return data


def _without(key):
    composition = blocks.default_composition()
    next(e for e in composition if e["blok"] == key)["zap"] = False
    return composition


def _first(key):
    composition = blocks.default_composition()
    entry = next(e for e in composition if e["blok"] == key)
    composition.remove(entry)
    composition.insert(1, entry)
    return composition


def test_koncept_vznikne_podle_nejkonkretnejsi_sablony(lab):
    admin, admin_client = _user(lab, "spravce", Role.ADMIN)
    _, eva = _user(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                   all_sports=False)
    # obecná šablona pro trenéra (správce): bez vývoje; florbal (Eva): postava hned za hlavičkou
    admin_client.post(_url(Audience.COACH), _post(_without("vyvoj")))
    eva.post(_url(Audience.COACH, lab["florbal"]), _post(_first("postava")))
    florbal = services.build_draft(_session(lab, "florbal"), user=admin, audience=Audience.COACH)
    hokej = services.build_draft(_session(lab, "hokej"), user=admin, audience=Audience.COACH)
    athlete = services.build_draft(_session(lab, "hokej", day=date(2026, 3, 2)), user=admin,
                                   audience=Audience.ATHLETE)
    assert [e["blok"] for e in florbal.composition][:2] == ["hlavicka", "postava"]
    assert florbal.composition_source == "podoba Florbal – pro trenéra"
    assert not next(e for e in hokej.composition if e["blok"] == "vyvoj")["zap"]
    assert hokej.composition_source == "vlastní podoba pracoviště pro trenéra"
    # bez vlastní podoby: klient a trenér krátkou zprávu, lékař podrobnou
    assert athlete.composition == blocks.default_composition(audience=Audience.ATHLETE)
    assert athlete.composition != blocks.default_composition()
    assert athlete.composition_source == "výchozí podoba"
    assert blocks.composition_for(lab["org"], blocks.TESTING, Audience.CLINICIAN)[0] \
        == blocks.default_composition()
    assert "Vývoj v čase" not in services.render_html(hokej)
    template = ReportTemplate.objects.get(sport=lab["florbal"])
    assert template.changed_by_name == "Eva Metodická"
    # přehled: u trenéra vlastní podoba pracoviště, florbal zvlášť dole i s tím, kdo ho upravil
    page = admin_client.get(reverse("report_templates")).content.decode()
    general, own = page.split('id="zvlast"')
    assert general.count("vlastní podoba") == 1 and "krátká, 1 až 2 strany" in general
    assert "Florbal" in own and "Eva Metodická" in own and own.count(">Upravit</a>") == 1


def test_opravneni_k_sablonam(lab):
    _, eva = _user(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                   all_sports=False)
    _, laborant = _user(lab, "laborant", Role.LAB)
    composition = _first("postava")
    # obecnou šablonu metodik s výběrem sportů neuloží, cizí sport ani neotevře
    assert eva.post(_url(Audience.COACH), _post(composition)).status_code == 403
    assert eva.get(_url(Audience.COACH, lab["hokej"])).status_code == 404
    page = eva.get(_url(Audience.COACH)).content.decode()
    assert "Vy tu jen čtete" in page and 'value="ulozit"' not in page
    # laborant (bez nastavení sportů) čte, neuloží
    assert laborant.get(reverse("report_templates")).status_code == 200
    assert laborant.post(_url(Audience.COACH, lab["florbal"]), _post(composition)).status_code == 403
    assert not ReportTemplate.objects.exists()
    # svůj sport ano
    eva.post(_url(Audience.COACH, lab["florbal"]), _post(composition))
    assert ReportTemplate.objects.filter(sport=lab["florbal"]).count() == 1


def test_sablona_neskryje_nalezy_ani_doporuceni(lab):
    _, admin = _user(lab, "spravce", Role.ADMIN)
    composition = blocks.default_composition()
    for e in composition:
        if e["blok"] in ("nalezy", "doporuceni"):
            e["zap"] = False
    admin.post(_url(Audience.ATHLETE), _post(composition))
    template = ReportTemplate.objects.get()
    assert all(e["zap"] for e in template.composition if e["blok"] in ("nalezy", "doporuceni"))
    # v podobě pro všechny zprávy je povinná část vždy – skrýt ji jde jen u jedné s důvodem
    assert "Skrýt ji jde jen u konkrétní zprávy" in admin.get(_url(Audience.ATHLETE)).content.decode()


def test_predvolba_smazani_a_vraceni_ze_sablony(lab):
    admin, client = _user(lab, "spravce", Role.ADMIN)
    url = _url(Audience.ATHLETE, lab["florbal"])
    client.post(url, {"akce": "predvolba:sportovec"})
    template = ReportTemplate.objects.get()
    assert template.composition == blocks.default_composition(audience=Audience.ATHLETE)
    client.post(url, {"akce": "predvolba:vychozi"})
    template.refresh_from_db()
    assert template.composition == blocks.default_composition()
    # koncept podle šablony, u zprávy upravený, pak vrácený ze šablony
    report = services.build_draft(_session(lab, "florbal"), user=admin, audience=Audience.ATHLETE)
    compose = reverse("report_compose", args=[report.pk])
    changed = [dict(e) for e in report.composition]
    next(e for e in changed if e["blok"] == "postava")["zap"] = False
    client.post(compose, _post(changed))
    report.refresh_from_db()
    assert report.composition_source == "podoba Florbal – pro klienta (upraveno u zprávy)"
    client.post(compose, {"akce": "vychozi"})
    report.refresh_from_db()
    assert report.composition == template.composition
    assert report.composition_source == "podoba Florbal – pro klienta"
    # smazaná šablona: platí obecná, nebo výchozí skladba
    client.post(url, {"akce": "smazat"})
    assert not ReportTemplate.objects.exists()
    assert blocks.composition_for(lab["org"], blocks.TESTING, Audience.ATHLETE,
                                  lab["florbal"])[1] == "výchozí podoba"


def test_sablony_se_prenaseji_s_nastavenim(lab):
    _, client = _user(lab, "spravce", Role.ADMIN)
    client.post(_url(Audience.COACH, lab["florbal"]), _post(_first("postava"), poznamka="Florbal"))
    client.post(_url(Audience.CLINICIAN), _post(_without("vyvoj")))
    data = transfer.export_catalog()
    assert len(data["sablony_zprav"]) == 2
    saved = {(t.sport_id, t.audience): t.composition for t in ReportTemplate.objects.all()}
    ReportTemplate.objects.all().delete()
    counts = transfer.import_catalog(data)
    assert counts["podoby zpráv"]["nove"] == 2
    assert {(t.sport_id, t.audience): t.composition for t in ReportTemplate.objects.all()} == saved
    assert ReportTemplate.objects.get(sport=lab["florbal"]).note == "Florbal"
    assert transfer.import_catalog(data)["podoby zpráv"]["beze_zmeny"] == 2
    # smazání sportu řekne, že jeho šablony zmizí
    assert any("vlastní podoby zpráv pro sport: 1" in r for r in sport_delete_plan(lab["florbal"])["removed"])


def test_nahled_sablony_na_poslednim_testovacim_dni(lab):
    _, client = _user(lab, "spravce", Role.ADMIN)
    client.post(_url(Audience.COACH, lab["florbal"]), _post(_without("vyvoj")))
    preview = reverse("report_template_preview", args=[blocks.TESTING, Audience.COACH,
                                                       lab["florbal"].pk])
    assert client.get(preview).status_code == 404          # zatím žádný testovací den
    _session(lab, "florbal")
    response = client.get(preview)
    html = response.content.decode()
    assert response["X-Frame-Options"] == "SAMEORIGIN"
    assert "UKÁZKA" in html and "2. Výsledky testů" in html and "Vývoj v čase" not in html
    assert "Tady bude text, který se napíše u konkrétní zprávy." in html
