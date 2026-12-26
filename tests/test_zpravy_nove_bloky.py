"""
Nové bloky zprávy: 3 hlavní zprávy, profil klienta, vlastní graf, připravenost
a dotazníky, postavení ve skupině, kvalita měření, akční plán, jak testy
probíhají, živá verze (QR), vlastní text – a fakta pro model jen z bloků, které
ve zprávě jsou (kontrola čísel pak nepustí do textu skrytou část).
"""

from datetime import date

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog.models import MetricDef, Norm, Protocol
from apps.core.models import Organization, Role, User
from apps.measurements import questionnaires
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import block_data, blocks, facts, narrative, services
from apps.reports.models import Audience
from apps.rules.models import Rule, Severity
from apps.subjects.models import Consent, Sex, Sport, Subject
from tests.zpravy import Stranka, neklikaci_texty

DAY1, DAY2 = date(2026, 1, 10), date(2026, 3, 1)


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.PUBLIC_BASE_URL = ""
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    sport = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=sport,
                                     sex=Sex.FEMALE, birth_year=2006)
    MetricDef.objects.filter(code="cmj_height").update(mdc=2.0)
    MetricDef.objects.filter(code="imtp_peak_force").update(mdc=100.0)
    for code, mean, sd in (("cmj_height", 30.0, 4.0), ("imtp_peak_force", 2000.0, 300.0),
                           ("grip_strength", 35.0, 5.0)):
        Norm.objects.create(metric=MetricDef.objects.get(code=code), mean=mean, sd=sd,
                            source_citation="Smyšlená norma 2026")
    return {"org": org, "sport": sport, "user": user, "subject": subject}


def zmer(subject, day, protocol, code, values):
    session, _ = TestSession.objects.get_or_create(organization=subject.organization,
                                                   subject=subject, date=day)
    run, _ = ProtocolRun.objects.get_or_create(session=session,
                                               protocol=Protocol.objects.get(code=protocol))
    metric = MetricDef.objects.get(code=code)
    for number, value in enumerate(values, start=1):
        trial, _ = Trial.objects.get_or_create(protocol_run=run, number=number)
        Measurement.objects.create(trial=trial, metric=metric, value=value)
    return session


def ranni(session, **answers):
    q = questionnaires.questionnaire("ranni", session.organization)
    values = {q.questions.get(code=code): value for code, value in answers.items()}
    return questionnaires.save(session, q, values, source="operator")


def _two_days(data, *, imtp_today=1700.0, cmj_today=(34.0, 34.4)):
    s = data["subject"]
    for day, cmj, imtp, grip in ((DAY1, (30.0, 30.4), 2000.0, 40.0),
                                 (DAY2, cmj_today, imtp_today, 41.0)):
        zmer(s, day, "cmj", "cmj_height", list(cmj))
        zmer(s, day, "imtp", "imtp_peak_force", [imtp])
        session = zmer(s, day, "grip", "grip_strength", [grip])
        ranni(session, spanek_h=7 if day == DAY1 else 5, unava=3 if day == DAY1 else 7)
    return session


def _report(data, *composition, audience=Audience.COACH, rule=True):
    session = _two_days(data)
    if rule:
        Rule.objects.create(code="nizky_imtp", name="Nízká síla", severity=Severity.HIGH,
                            condition={"metric": "imtp_peak_force", "op": "<", "value": 1900},
                            finding_template="Vrcholová síla {value_txt} N je pod {threshold_txt} N.",
                            recommendation_template="Zařadit silový trénink dolních končetin.")
    report = services.build_draft(session, user=data["user"], audience=audience)
    if composition:
        report.composition = blocks.normalize([blocks.item(k) if isinstance(k, str)
                                               else blocks.item(k[0], **k[1])
                                               for k in composition])
        report.save()
    return report


def _block(report, key):
    context = services.report_context(report)
    return next((b for b in context["blocks"] if b["blok"] == key), None), context


def test_hlavni_zpravy_z_cisel_tabulek(lab):
    report = _report(lab, "hlavicka", ("hlavni_zpravy", {"pocet": 3}), "nalezy", "doporuceni")
    block, _ = _block(report, "hlavni_zpravy")
    items = block["data"]["items"]
    # síla je v nálezu, výška ve zlepšení – maximum výšky ani zhoršení síly se neopakují;
    # osobní maximum je u stisku (41 kg, dosud nejvíc)
    assert [i["druh"] for i in items] == ["pozor", "zlepseni", "maximum"]
    assert items[2]["nadpis"] == f"Osobní maximum: {MetricDef.objects.get(code='grip_strength').name}"
    finding = report.session.findings.get()
    assert items[0]["text"] == finding.text == "Vrcholová síla 1700 N je pod 1900 N."
    assert items[1]["nadpis"] == f"Zlepšení: {MetricDef.objects.get(code='cmj_height').name}"
    assert "34,2 cm; minule 30,2 cm" in items[1]["text"] and "změna +4" in items[1]["text"]
    html = services.render_html(report)
    assert "Hlavní zprávy" in html and html.index("Hlavní zprávy") < html.index("Nálezy</h2>")
    # bez změn nad MDC a bez nálezů: výsledky stabilní
    stable = block_data.highlights(report, {"session": report.session, "results": [],
                                            "findings": []}, {"pocet": 3})
    assert stable["items"][0]["druh"] == "stabilni"


def test_profil_sportovce_v_percentilech_normy(lab):
    report = _report(lab, "hlavicka", "profil")
    block, _ = _block(report, "profil")
    axes = {a["label"]: a for a in block["data"]["axes"]}
    assert set(axes) == set(MetricDef.objects.filter(
        code__in=["cmj_height", "imtp_peak_force", "grip_strength"]).values_list("name", flat=True))
    cmj = next(a for a in block["data"]["axes"] if a["label"].startswith("Výška"))
    assert cmj["position"].startswith("≈ P") and 80 < cmj["raw"] < 90     # z ≈ +1,05
    html = services.render_html(report)
    assert "Profil klienta</h2>" in html and "<polygon" in html and "vně = lepší" in html


def test_vlastni_graf_vyvoj_dva_a_sloupce(lab):
    cmj = MetricDef.objects.get(code="cmj_height").pk
    imtp = MetricDef.objects.get(code="imtp_peak_force").pk
    report = _report(lab, "hlavicka",
                     ("vlastni_graf", {"nadpis": "Výskok", "typ": "vyvoj", "ukazatele": [cmj]}),
                     ("vlastni_graf", {"nadpis": "Síla a výskok", "typ": "dva",
                                       "ukazatele": [imtp, cmj]}),
                     ("vlastni_graf", {"nadpis": "Sloupce", "typ": "sloupce", "ukazatele": [cmj],
                                       "popis": "Popisek metodika."}), "nalezy", "doporuceni")
    html = services.render_html(report)
    assert "1. Výskok</h2>" in html and "2. Síla a výskok</h2>" in html
    assert "3. Sloupce</h2>" in html and "Popisek metodika." in html
    assert "Každý bod je jeden testovací den" in html
    # okénko u grafu nabídne ukazatele, které má klient změřené
    client = Client()
    client.force_login(lab["user"])
    part = next(e["id"] for e in report.composition if e["blok"] == "vlastni_graf")
    okenko = client.get(reverse("report_edit", args=[report.pk]),
                        {"okno": "cast", "klic": part, "pro": report.audience}).content.decode()
    grip = MetricDef.objects.get(code="grip_strength")
    assert f'value="{cmj}" checked' in okenko and grip.name in okenko
    assert "Odstranit tuhle část" in okenko


def test_pripravenost_dotazniky_v_case(lab, monkeypatch):
    report = _report(lab, "hlavicka", "pripravenost")
    block, _ = _block(report, "pripravenost")
    table = block["data"]["dotazniky"]
    assert table["columns"] == [DAY1, DAY2]
    unava = next(r for r in table["rows"] if r["label"].startswith("Jak velkou únavu"))
    assert unava["values"] == ["3", "7"]
    # semafor (když den dá dost signálů) se ukáže i s vysvětlením
    from apps.analytics import readiness

    monkeypatch.setattr(readiness, "for_session", lambda session: {
        "color": "oranžová", "label": "pozor", "tone": "warn", "count": 2, "evaluated": 5,
        "signals_txt": "únava, spánek", "against_text": "minulému měření"})
    html = services.render_html(report)
    assert "Semafor: oranžová – pozor" in html and "ne diagnóza" in html


def test_postaveni_ve_skupine_jen_souhrn_skupiny(lab):
    org = lab["org"]
    report = _report(lab, "hlavicka", "skupina")
    assert _block(report, "skupina")[0] is None              # reference vypnuté
    org.reference_enabled = True
    org.save()
    Consent.objects.create(subject=lab["subject"], scope=Consent.Scope.RESEARCH,
                           granted_on=date(2026, 1, 1))
    for i in range(8):
        other = Subject.objects.create(organization=org, code=f"JINA-{i}", sport=lab["sport"],
                                       sex=Sex.FEMALE, birth_year=2006)
        zmer(other, DAY2, "cmj", "cmj_height", [28.0 + i])
        Consent.objects.create(subject=other, scope=Consent.Scope.RESEARCH,
                               granted_on=date(2026, 1, 1))
    block, _ = _block(report, "skupina")
    item = block["data"]["items"][0]
    assert item["metric"].code == "cmj_height" and item["band"].n == 9
    assert item["position"] == "nad P75" and item["tier"] == "top"
    html = services.render_html(report)
    assert "Postavení ve skupině</h2>" in html and "n = 9" in html
    assert "JINA-" not in html                                 # žádní jednotlivci


def test_kvalita_mereni_hlida_rozptyl_pokusu(lab):
    s = lab["subject"]
    zmer(s, DAY2, "cmj", "cmj_height", [30.0, 38.0])           # rozptyl nad 10 %
    session = zmer(s, DAY2, "imtp", "imtp_peak_force", [2000.0, 2010.0])
    report = services.build_draft(session, user=lab["user"])
    report.composition = blocks.normalize([blocks.item("hlavicka"), blocks.item("kvalita")])
    report.save()
    block, _ = _block(report, "kvalita")
    rows = {r["name"]: r for t in block["data"]["tests"] for r in t["rows"]}
    names = {m.code: m.name for m in MetricDef.objects.filter(code__in=["cmj_height",
                                                                        "imtp_peak_force"])}
    assert rows[names["cmj_height"]]["warn"] and not rows[names["imtp_peak_force"]]["warn"]
    assert "▲ víc než obvykle" in services.render_html(report)


def test_akcni_plan_termin_zamereni_a_odkaz_na_doporuceni(lab):
    report = _report(lab, "hlavicka", "doporuceni", ("akcni_plan", {"tydnu": "6"}))
    block, _ = _block(report, "akcni_plan")
    plan = block["data"]
    assert plan["next_date"] == date(2026, 4, 12) and plan["chapter"] == 2   # 1. Nálezy
    imtp = MetricDef.objects.get(code="imtp_peak_force").name
    assert any(f.startswith(f"{imtp}: zhoršení") for f in plan["focus"])
    html = services.render_html(report)
    assert "do 12. 4. 2026 (za 6 týdnů)" in html and "jsou v kapitole 2." in html
    # skrytá doporučení plán nevypíše
    for e in report.composition:
        if e["blok"] == "doporuceni":
            e["zap"], e["duvod"] = False, "Probereme na konzultaci."
    report.save()
    html = services.render_html(report)
    assert "Zařadit silový trénink" not in html and "jsou v kapitole" not in html


def test_jak_testy_probihaji_a_vlastni_text(lab):
    Protocol.objects.filter(code="cmj").update(athlete_text="Třikrát vyskočíte z podřepu.")
    report = _report(lab, "hlavicka", "jak_test_probiha",
                     ("text", {"nadpis": "Sezóna", "text": "Blíží se play-off."}))
    html = services.render_html(report)
    assert "Jak testy probíhají</h2>" in html and "Třikrát vyskočíte z podřepu." in html
    assert ". Sezóna</h2>" in html and "Blíží se play-off." in html
    Protocol.objects.update(athlete_text="")
    assert _block(report, "jak_test_probiha")[0] is None


def test_qr_na_zivou_verzi_jen_s_adresou_a_portalem(lab, settings):
    report = _report(lab, "hlavicka", "qr", audience=Audience.ATHLETE)
    assert _block(report, "qr")[0] is None                    # bez veřejné adresy
    client = Client()
    client.force_login(lab["user"])
    okenko = client.get(reverse("report_edit", args=[report.pk]),
                        {"okno": "pridat", "za": "b1"}).content.decode()
    assert "Které části teď nemají co ukázat" in okenko and "PUBLIC_BASE_URL" in okenko
    settings.PUBLIC_BASE_URL = "https://ftvs.example"
    block, _ = _block(report, "qr")
    assert block["data"]["url"] == (
        "https://ftvs.example" + reverse("portal_report", args=[report.subject_id, report.pk]))
    assert "<svg" in services.render_html(report) and "Živá verze zprávy" in services.render_html(report)
    doctor = services.build_draft(report.session, user=lab["user"], audience=Audience.CLINICIAN)
    doctor.composition = blocks.normalize([blocks.item("hlavicka"), blocks.item("qr")])
    assert block_data.qr(doctor, {}, {}) is None


def test_fakta_pro_model_jen_z_bloku_ve_zprave(lab):
    report = _report(lab, *blocks.DEFAULTS[blocks.TESTING])
    session = report.session
    findings = list(session.findings.all())
    full = facts.build(session, findings, [], composition=report.composition)
    assert {"vyvoj", "cile", "asymetrie", "nalezy", "doporuceni_z_pravidel"} <= set(full)
    assert full["nalezy"] and "dalsi_testovani" not in full
    hidden = [dict(e) for e in report.composition]
    for e in hidden:
        if e["blok"] in ("vyvoj", "postava"):
            e["zap"] = False
        if e["blok"] == "nalezy":
            e["zap"], e["duvod"] = False, "osobně"
    hidden.append(blocks.item("akcni_plan", tydnu="8"))
    reduced = facts.build(session, findings, [], composition=hidden)
    assert not {"vyvoj", "cile", "asymetrie", "nalezy", "nalezy_bez_doporuceni"} & set(reduced)
    assert reduced["dalsi_testovani"] == {"do": "26. 4. 2026", "za_tydnu": 8}
    # kontrola čísel: číslo ze skrytého nálezu už text neprojde
    assert narrative.verify_numbers("Vrcholová síla 1 700 N je pod 1 900 N.", [], reduced)


def test_hotove_podoby_podle_ctenare():
    """Co jde vybrat jako začátek vlastní podoby: krátká pro klienta a trenéra, podrobné dvě."""
    labels = dict(blocks.presets(blocks.TESTING))
    assert list(labels) == ["sportovec", "trener", "vychozi", "lekar"]
    keys = {k: [e["blok"] for e in blocks.preset(blocks.TESTING, k)] for k in labels}
    for reader in ("sportovec", "trener"):
        assert blocks.preset(blocks.TESTING, reader) == blocks.default_composition(audience=reader)
        assert blocks.is_short(blocks.preset(blocks.TESTING, reader))
        # za hlavičkou co klient absolvoval a co dostává (produkty), pak to hlavní a co s tím
        assert keys[reader][:4] == ["hlavicka", "produkty", "hlavni", "co_s_tim"]
    assert set(keys["trener"]) - set(keys["sportovec"]) == {"klicove_tabulka"}
    assert not blocks.is_short(blocks.preset(blocks.TESTING, "vychozi"))
    # podrobná pro lékaře má nálezy a doporučení první, nároky sportu až za nimi
    clinician = keys["lekar"]
    assert "kvalita" in clinician and clinician[:2] == ["hlavicka", "produkty"]
    assert clinician.index("doporuceni") < clinician.index("naroky") < clinician.index("vysledky")


def test_profil_s_mene_nez_tremi_ukazateli_jako_pruhy_s_vlastni_vysvetlivkou(lab):
    Norm.objects.exclude(metric__code="cmj_height").delete()
    report = _report(lab, "hlavicka", "profil")
    block, _ = _block(report, "profil")
    assert len(block["data"]["axes"]) == 1 and not block["data"]["radar"]
    html = services.render_html(report)
    profil = html.split("Profil klienta</h2>")[1].split("</figure>")[0]
    assert "<polygon" not in profil and "Poloha tečky na pruhu" in profil
    assert "vpravo = lepší" in profil and "mezikruží" not in profil


def test_na_kazdy_text_kazde_casti_se_da_kliknout(lab, settings):
    """Žádná část zprávy nemá text, na který by se kliknout nedalo – ani ty méně obvyklé."""
    settings.PUBLIC_BASE_URL = "https://ftvs.example"
    Protocol.objects.filter(code="cmj").update(athlete_text="Třikrát vyskočíte z podřepu.")
    volne = [("vlastni_graf", {"nadpis": "Výskok", "typ": "vyvoj", "popis": "Věta ke grafu."}),
             ("text", {"nadpis": "Sezóna", "text": "Blíží se play-off."})]
    keys = [b.key for b in blocks.available(blocks.TESTING) if not b.multiple]
    report = _report(lab, *keys, *volne, audience=Audience.ATHLETE)
    client = Client()
    client.force_login(lab["user"])
    for pro in ("sportovec",):
        page = Stranka(client, report, pro)
        for tisk in (False, True):
            html = page.zprava(tisk=tisk)
            assert neklikaci_texty(html) == [], (pro, tisk)
            # každá část, kterou jde skrýt nebo posunout, má nadpis, na který se klikne
            shown = [b["id"] for b in services.report_context(report)["blocks"]
                     if not b["typ"].fixed]
            assert {part for part, _ in page.casti(tisk=tisk)} >= set(shown), tisk
