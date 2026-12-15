"""
Zdůvodnění metodiky z článků (Články → článek → Zdůvodnění metodiky; Metodika testování →
Testy → test; apps/evidence/justifications.py):

- AI při zpracování článku vypíše, co článek dokládá o testu – proč tento test a jak se
  měří – s doslovnou větou; věta musí v textu stát a čísla tvrzení v ní; přesnost měření
  vznikne z čísel spolehlivosti (ICC, SEM) se stejnou větou;
- na stránce článku jsou předvyplněné návrhy (test podle článku a ukazatele); kdo o testu
  rozhoduje (správce, metodik odpovědný za druh testu), uloží platné zdůvodnění, ostatní
  návrh – ten schválí odpovědný metodik na stránce článku nebo u testu;
- u testu jsou platná zdůvodnění po třech otázkách s odkazem na článek;
- přenáší se s katalogem (bez přihlašovacích jmen) a jde to i vnějším vchodem.
"""

import json

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog import transfer
from apps.catalog.models import MetricDef, Protocol
from apps.core import access
from apps.core.models import AuditLog, Organization, Role, User
from apps.evidence import ai_draft, justifications
from apps.evidence.models import Article, Justification
from apps.evidence.pdf_article import norm
from tests.test_vchody import _client as outer_client
from tests.test_vchody import outer

PURPOSE_QUOTE = ("Countermovement jump height was strongly related to 10-m sprint time in "
                 "junior players (r = -0.71).")
PROCEDURE_QUOTE = ("Players performed three maximal jumps with hands on hips, separated by "
                   "60 s of rest, and the best jump was analysed.")
RELIABILITY_QUOTE = ("The standard error of measurement for jump height was 0.8 cm and the "
                     "intraclass correlation coefficient was 0.94.")
PURPOSE = {"test": "countermovement jump na silové plošině", "velicina": "Výška výskoku",
           "druh": "proc", "tvrzeni": "Výška výskoku úzce souvisí se sprintem na 10 m "
           "(r = -0,71).", "citace": PURPOSE_QUOTE}
PROCEDURE = {"test": "countermovement jump", "velicina": "", "druh": "postup",
             "tvrzeni": "Tři maximální výskoky s rukama v bok, 60 s pauza, hodnotí se nejlepší.",
             "citace": PROCEDURE_QUOTE}
RELIABILITY = [{"velicina": "Výška výskoku", "statistika": "SEM", "hodnota": 0.8,
                "jednotka": "cm", "populace": "florbalistky 16–19 let",
                "citace": RELIABILITY_QUOTE},
               {"velicina": "Výška výskoku", "statistika": "ICC", "hodnota": 0.94,
                "jednotka": "", "populace": "florbalistky 16–19 let",
                "citace": RELIABILITY_QUOTE}]


def _podklady(**parts):
    return {"prahy": [], "poznatky": [], "spolehlivost": RELIABILITY, "referencni_hodnoty": [],
            "zduvodneni": [PURPOSE, PROCEDURE], "zahozeno": [], "model": "m",
            "zdroj": ai_draft.SOURCE_PDF, "vytvoreno": "2026-12-01T10:00:00", **parts}


def _user(org, username, role, *, name=("", ""), **grants):
    user = User.objects.create(username=username, organization=org, role=role,
                               first_name=name[0], last_name=name[1],
                               is_staff=role == Role.ADMIN)
    if grants:
        access.grant(user, **grants)
    client = Client()
    client.force_login(user)
    return user, client


@pytest.fixture
def lab(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    cmj = Protocol.objects.get(code="cmj")
    metric = MetricDef.objects.get(code="cmj_height")
    article = Article.objects.create(
        title="Jump testing in junior floorball", year=2021, authors="Dvorak C, Novy D",
        journal="J Strength", status=Article.Status.APPROVED,
        abstract=f"Background. {PURPOSE_QUOTE} Methods. {PROCEDURE_QUOTE}",
        ai_podklady=_podklady())
    article.protocols.add(cmj)
    article.metrics.add(metric)
    admin, client = _user(org, "spravce", Role.ADMIN, name=("Alena", "Správcová"))
    return {"org": org, "cmj": cmj, "metric": metric, "article": article, "admin": admin,
            "client": client}


def _subject(lab, metric=True):
    return f"p{lab['cmj'].pk}" + (f"-m{lab['metric'].pk}" if metric else "")


# --- čtení článku ----------------------------------------------------------------------------

def test_cteni_zduvodneni_z_clanku():
    items = ai_draft._justifications([
        {**PURPOSE, "druh": "Platnost"}, {**PROCEDURE, "druh": "protokol"},
        {**PURPOSE, "druh": "spolehlivost"}, {**PURPOSE, "druh": "výklad"},   # neznámý druh
        {**PURPOSE, "citace": ""}, {**PURPOSE, "tvrzeni": " "}, "nesmysl",
    ] + [PROCEDURE] * 8)
    assert [i["druh"] for i in items[:3]] == ["proc", "postup", "presnost"]
    assert len(items) == ai_draft.MAX_JUSTIFICATIONS
    assert items[0] == {**PURPOSE, "druh": "proc"}


def test_veta_musi_stat_v_textu_a_cisla_ve_vete():
    haystack = norm(f"Intro. {PURPOSE_QUOTE} {PROCEDURE_QUOTE} End.")
    invented = {**PURPOSE, "tvrzeni": "Výška výskoku souvisí se sprintem (r = 0,85)."}
    missing = {**PROCEDURE, "citace": "Players jumped as high as they could."}
    kept, dropped = ai_draft.verify_basis({"zduvodneni": [PURPOSE, PROCEDURE, invented,
                                                          missing]}, haystack)
    assert kept["zduvodneni"] == [PURPOSE, PROCEDURE]
    label = ai_draft.LABELS["zduvodneni"]
    assert dropped == [
        {"co": label, "text": "Výška výskoku", "duvod": "číslo 0,85 ve větě není"},
        {"co": label, "text": PROCEDURE["tvrzeni"][:80], "duvod": "věta v textu článku není"}]


def test_prompt_zada_zduvodneni():
    text = ai_draft.prompt()
    assert '"zduvodneni"' in text and '"proc"' in text and '"postup"' in text
    assert '"referencni_hodnoty" \\\na "zduvodneni" opiš' not in text      # jedna věta pravidla
    assert 'a "zduvodneni" opiš' in text


# --- návrhy na stránce článku ----------------------------------------------------------------

def test_navrhy_z_podkladu_s_predvybranym_testem(lab):
    purpose, procedure, precision = justifications.candidates(lab["article"])
    subject = _subject(lab)
    assert (purpose["kind"], purpose["subject"], purpose["quote"]) == ("proc", subject,
                                                                        PURPOSE_QUOTE)
    # bez veličiny: test podle článku (článek je navázaný na jediný test)
    assert (procedure["kind"], procedure["subject"]) == ("postup", f"p{lab['cmj'].pk}")
    # přesnost: čísla spolehlivosti se stejnou větou jako jedno zdůvodnění
    assert precision["kind"] == "presnost" and precision["subject"] == subject
    assert precision["statement"] == ("Výška výskoku: SEM 0,8 cm, ICC 0,94 "
                                      "(florbalistky 16–19 let).")
    assert precision["kind_label"] == "Jak přesně měří"
    assert all(c["saved"] is None for c in (purpose, procedure, precision))


def test_test_s_jedinym_ukazatelem_a_predvyber_podle_druhu_testu(lab):
    grip = Protocol.objects.get(code="grip")
    article = lab["article"]
    article.protocols.add(grip)
    options = justifications.subjects()
    option = next(o for o in options if o["protocol"] == grip)
    assert option["single"] and option["metrics"] == []          # jen „Síla stisku ruky“
    assert justifications.guess_subject(article, "", "Síla stisku ruky", options) == f"p{grip.pk}"
    # test podle druhu testu (Dynamometrie) i v jiném tvaru slova
    assert justifications.guess_subject(article, "ruční dynamometr", "", options) == f"p{grip.pk}"
    assert justifications.guess_subject(article, "něco jiného", "", options) == ""   # 2 testy
    cmj = next(o for o in options if o["protocol"] == lab["cmj"])
    assert not cmj["single"] and len(cmj["metrics"]) > 1


def test_stranka_clanku_ukaze_zduvodneni(lab):
    html = lab["client"].get(f"/clanky/{lab['article'].pk}/").content.decode()
    assert "data-zduvodneni" in html and html.count("data-zduvodneni-navrh") == 3
    assert 'id="zduvodneni-z0"' in html and 'id="zduvodneni-s0"' in html
    assert PROCEDURE_QUOTE in html and "Zapsat zdůvodnění ručně" in html
    assert f'value="{_subject(lab)}" selected' in html


def test_starsi_podklady_bez_zduvodneni(lab):
    article = lab["article"]
    basis = _podklady(spolehlivost=[])
    del basis["zduvodneni"]
    article.ai_podklady = basis
    article.save()
    html = lab["client"].get(f"/clanky/{article.pk}/").content.decode()
    assert "zpracujte ho znovu pomocí AI" in html and "data-zduvodneni-navrh" not in html


# --- uložení a schválení ---------------------------------------------------------------------

def _save(client, lab, **values):
    data = {"polozka": "z0", "predmet": _subject(lab), "druh": "proc",
            "tvrzeni": PURPOSE["tvrzeni"], **values}
    return client.post(reverse("article_justification", args=[lab["article"].pk]), data,
                        follow=True)


def _messages(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]


def test_spravce_ulozi_platne_zduvodneni(lab):
    response = _save(lab["client"], lab, tvrzeni="  Výška výskoku  souvisí se sprintem. ")
    assert response.redirect_chain[-1][0].endswith(f"/clanky/{lab['article'].pk}/#zduvodneni")
    assert any("Zdůvodnění platí" in m for m in _messages(response))
    saved = Justification.objects.get()
    assert (saved.protocol, saved.metric, saved.kind) == (lab["cmj"], lab["metric"], "proc")
    assert saved.statement == "Výška výskoku souvisí se sprintem."
    assert (saved.quote, saved.quote_verified, saved.source) == (PURPOSE_QUOTE, True, "ai")
    assert (saved.status, saved.decided_by, saved.ai_model) == ("schvaleno", lab["admin"], "m")
    assert saved.proposed_by_name == saved.decided_by_name == "Alena Správcová"
    assert AuditLog.objects.filter(action=AuditLog.Action.CREATE,
                                   object_id=str(saved.pk)).exists()
    # návrh z věty zmizí, záznam je v seznamu; druhé uložení téže věty nic nepřidá
    html = response.content.decode()
    assert 'id="zduvodneni-z0"' not in html and f'data-zduvodneni-zaznam="{saved.pk}"' in html
    assert any("už je uložené" in m for m in _messages(_save(lab["client"], lab)))
    assert Justification.objects.count() == 1

    # u testu: pod otázkou „Proč tento test“ s odkazem na článek
    html = lab["client"].get(reverse("test_edit", args=[lab["cmj"].pk])).content.decode()
    assert "data-zduvodneni-testu" in html and "Výška výskoku souvisí se sprintem." in html
    assert "Dvorak C (2021)" in html and "data-zduvodneni-navrhy" not in html


def test_navrh_od_metodika_sportu_schvali_metodik_testu(lab):
    org = lab["org"]
    _, eva = _user(org, "eva", Role.METHODOLOGIST, settings_sports=True, settings_tests=False,
                   articles=True)
    jan, jan_client = _user(org, "jan", Role.METHODOLOGIST, name=("Jan", "Testový"),
                            settings_tests=True, all_families=False, families=["force_plate"],
                            articles=False)
    response = _save(eva, lab, polozka="s0", druh="presnost",
                     tvrzeni="Výška výskoku: SEM 0,8 cm, ICC 0,94.")
    assert any("uložené jako návrh – schválí ho Jan Testový" in m for m in _messages(response))
    proposal = Justification.objects.get()
    assert proposal.status == "navrh" and proposal.decided_by is None
    # metodik sportu nerozhoduje (testy nenastavuje); metodik jiného druhu testu také ne
    assert eva.post(reverse("justification_decide", args=[proposal.pk]),
                    {"akce": "schvalit"}).status_code == 403
    _, ivo = _user(org, "ivo", Role.METHODOLOGIST, settings_tests=True, all_families=False,
                   families=["dynamometry"])
    response = ivo.post(reverse("justification_decide", args=[proposal.pk]),
                        {"akce": "schvalit"}, follow=True)
    assert any("rozhoduje správce nebo metodik odpovědný" in m for m in _messages(response))
    proposal.refresh_from_db()
    assert proposal.status == "navrh"

    # metodik testu: návrh vidí v Kdo za co odpovídá a na stránce testu, schválí ho jedním
    # klikem a vrátí se k testu
    test_url = reverse("test_edit", args=[lab["cmj"].pk])
    from apps.catalog import responsibility

    row = next(r for r in responsibility.kind_rows(jan) if r.key == "force_plate")
    gap = next(g for g in row.gaps if g.text.startswith("Zdůvodnění z článků"))
    assert gap.optional and gap.url == f"{test_url}#zduvodneni"
    html = jan_client.get(test_url).content.decode()
    assert "data-zduvodneni-navrhy" in html and "Výška výskoku: SEM 0,8 cm, ICC 0,94." in html
    response = jan_client.post(reverse("justification_decide", args=[proposal.pk]),
                               {"akce": "schvalit", "zpet": f"{test_url}#zduvodneni"},
                               follow=True)
    assert response.redirect_chain[-1][0] == f"{test_url}#zduvodneni"
    proposal.refresh_from_db()
    assert (proposal.status, proposal.decided_by) == ("schvaleno", jan)
    assert AuditLog.objects.filter(action=AuditLog.Action.UPDATE,
                                   object_id=str(proposal.pk)).exists()

    # vyřadit a vrátit; cizí adresa návratu se nepoužije
    decide = reverse("justification_decide", args=[proposal.pk])
    response = jan_client.post(decide, {"akce": "vyradit", "zpet": "https://jinde.example/"},
                               follow=True)
    assert response.redirect_chain[-1][0] == f"{test_url}#zduvodneni"
    proposal.refresh_from_db()
    assert proposal.status == "zamitnuto"
    assert "Výška výskoku: SEM" not in jan_client.get(test_url).content.decode()
    jan_client.post(decide, {"akce": "vratit"})
    proposal.refresh_from_db()
    assert proposal.status == "schvaleno"


def test_rucni_zduvodneni_a_kontrola_vety(lab):
    url = reverse("article_justification", args=[lab["article"].pk])
    client = lab["client"]
    client.post(url, {"predmet": f"p{lab['cmj'].pk}", "druh": "postup",
                      "tvrzeni": "Rozcvičení a tři pokusy.", "citace": PROCEDURE_QUOTE})
    client.post(url, {"predmet": f"p{lab['cmj'].pk}", "druh": "postup",
                      "tvrzeni": "Bez věty z článku."})
    client.post(url, {"predmet": f"p{lab['cmj'].pk}", "druh": "proc",
                      "tvrzeni": "Věta, která v článku není.", "citace": "Jumping is fun."})
    found, without, wrong = Justification.objects.order_by("pk")
    assert (found.source, found.quote_verified) == ("rucne", True)
    assert (without.quote, without.quote_verified) == ("", False)
    assert wrong.quote_verified is False
    html = client.get(f"/clanky/{lab['article'].pk}/").content.decode()
    assert html.count("věta v textu článku nenalezena") == 1


def test_chybne_ulozeni(lab):
    grip = Protocol.objects.get(code="grip")
    client = lab["client"]
    for values, error in (({"predmet": ""}, "Vyberte test, kterého se zdůvodnění týká."),
                          ({"predmet": f"p{grip.pk}-m{lab['metric'].pk}"},   # ukazatel jiného testu
                           "Vyberte test, kterého se zdůvodnění týká."),
                          ({"druh": "vyklad"}, "Vyberte, na kterou otázku zdůvodnění odpovídá."),
                          ({"tvrzeni": "  "}, "Napište česky, co článek o testu dokládá."),
                          ({"polozka": "z9"}, "Tuto větu z článku už nejde najít")):
        assert any(m.startswith(error) for m in _messages(_save(client, lab, **values))), values
    assert not Justification.objects.exists()
    assert client.get(reverse("article_justification",
                              args=[lab["article"].pk])).status_code == 405


def test_bez_opravneni(lab):
    _, laborant = _user(lab["org"], "laborant", Role.LAB, articles=False, settings_tests=False,
                        settings_sports=False)
    assert _save(laborant, lab).status_code == 403          # knihovnu neupravuje
    _save(lab["client"], lab)
    decide = reverse("justification_decide", args=[Justification.objects.get().pk])
    assert laborant.post(decide, {"akce": "vyradit"}).status_code == 403
    assert Justification.objects.get().is_approved
    # kdo knihovnu upravuje, ale testy nenastavuje, zapíše návrh – rozhodnout nesmí
    _, kurator = _user(lab["org"], "kurator", Role.METHODOLOGIST, articles=True,
                       settings_tests=False, settings_sports=False)
    assert kurator.post(decide, {"akce": "vyradit"}).status_code == 403
    response = _save(kurator, lab, polozka="z1", druh="postup", tvrzeni=PROCEDURE["tvrzeni"])
    assert any("uložené jako návrh" in m for m in _messages(response))


# --- přenos katalogu a vnější vchod ----------------------------------------------------------

def test_prenos_katalogu_tam_a_zpet(lab):
    _save(lab["client"], lab)
    saved = Justification.objects.get()
    data = json.loads(json.dumps(transfer.export_catalog(), default=str))
    item = next(i for i in data["zduvodneni"])
    assert (item["test"], item["metrika"], item["kind"]) == ("cmj", "cmj_height", "proc")
    assert item["uid"] == str(saved.uid) and "spravce" not in json.dumps(item)
    Justification.objects.all().delete()
    transfer.import_catalog(data, default_org=lab["org"])
    again = Justification.objects.get()
    assert (again.uid, again.protocol, again.metric, again.status) == (
        saved.uid, lab["cmj"], lab["metric"], "schvaleno")
    assert again.statement == saved.statement and again.decided_by_name == "Alena Správcová"


def test_zduvodneni_jde_i_vnejsim_vchodem(lab, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    with outer(settings):
        client = outer_client(lab["admin"])
        html = client.get(f"/clanky/{lab['article'].pk}/").content.decode()
        assert 'id="zduvodneni-z0"' in html
        _save(client, lab)
        assert "data-zduvodneni-testu" in client.get(
            reverse("test_edit", args=[lab["cmj"].pk])).content.decode()
    assert Justification.objects.get().is_approved
