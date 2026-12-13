"""
Souhrn za období ze stavebnicových bloků: výchozí skladba = dosavadní podoba,
šablony pro sport a čtenáře, skladatel u konceptu (doporučení v období skrýt jen
s důvodem), hlavní zprávy a vlastní graf za období, fakta pro model podle
skladby, živá verze v portálu a návrh skladby od modelu.
"""

import json
import re
from datetime import date

from django.test import Client
from django.urls import reverse

from apps.core.models import AuditLog, Role, User
from apps.reports import block_data, blocks, llm, period, proposal, services
from apps.reports.models import Audience, RecommendationReview, ReportTemplate
from apps.subjects import goals
from apps.subjects.models import Sharing
from tests.test_obdobi_a_doporuceni import _measure, _released, _user, _world, org  # noqa: F401
from tests.test_zpravy_skladba import _form

OD, DO = date(2026, 1, 1), date(2026, 6, 30)


def _setup(org, *, goal=True, audience=Audience.COACH):  # noqa: F811
    lab, client = _user(org, Role.LAB, "laborant")
    sport, protocol, metric, subject = _world(org)
    jan = _measure(org, subject, protocol, metric, date(2026, 1, 10), 30.0)
    mar = _measure(org, subject, protocol, metric, date(2026, 3, 10), 33.5)
    _measure(org, subject, protocol, metric, date(2026, 5, 10), 32.0)
    old = _released(jan, lab, note="Posilovat lýtka.", rules=["Zařadit plyometrii."])
    RecommendationReview.objects.create(session=mar, report=old, index=0,
                                        text="Zařadit plyometrii.", status="plnilo",
                                        reviewed_by=lab)
    if goal:
        goals.create(subject, metric, 35.0, due_date=date(2026, 12, 31))
    return {"lab": lab, "client": client, "sport": sport, "metric": metric, "subject": subject,
            "protocol": protocol, "old": old, "audience": audience}


def _draft(d, **kwargs):
    return period.build_draft(d["subject"], date_from=OD, date_to=DO, user=d["lab"],
                              audience=d["audience"], **kwargs)


def _headings(html):
    return re.findall(r"<h2>([^<]+)</h2>", html)


def test_vychozi_skladba_je_dosavadni_podoba_souhrnu(org):  # noqa: F811
    d = _setup(org)
    report = _draft(d)
    assert [e["blok"] for e in report.composition] == list(blocks.DEFAULTS[blocks.PERIOD])
    assert report.composition_source == "výchozí skladba" and report.summary_skladba
    html = services.render_html(report)
    assert _headings(html) == ["1. Souhrn", "2. Klíčové ukazatele za období",
                               "3. Hodnoty po měřeních", "4. Vývoj v období", "5. Cíle",
                               "6. Doporučení v období a jejich plnění"]
    assert "text sestavil: šablona" in html and "Měření v období" in html
    # bez cílů blok Cíle chybí a číslování pokračuje (jako dřív)
    d["subject"].goals.all().delete()
    html = services.render_html(report)
    assert "Cíle</h2>" not in html and "5. Doporučení v období a jejich plnění" in html
    # na stránce zprávy je skladba a tlačítko na skladatele
    page = d["client"].get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Skladba a úpravy zprávy" in page and "Klíčové ukazatele za období" in page
    assert reverse("report_compose", args=[report.pk]) in page


def test_sablona_souhrnu_pro_sport_a_hlavni_zpravy_za_obdobi(org):  # noqa: F811
    d = _setup(org)
    ReportTemplate.objects.create(organization=org, kind=blocks.PERIOD, audience=Audience.COACH,
                                  sport=d["sport"],
                                  composition=blocks.preset(blocks.PERIOD, "trener"))
    report = _draft(d)
    assert report.composition_source == "šablona Florbal – pro trenéra"
    keys = [e["blok"] for e in report.composition]
    assert keys[:3] == ["obdobi_hlavicka", "hlavni_zpravy", "souhrn"]
    html = services.render_html(report)
    assert "Hlavní zprávy" in html and "Zlepšení za období: Výška výskoku" in html
    # stejná čísla jako tabulka klíčových ukazatelů
    assert "30,0 cm (10. 1. 2026) → 32,0 cm (10. 5. 2026), změna +2,0 cm – zlepšení." in html
    # hodnoty po měřeních až za vývojem (pořadí ze šablony)
    assert _headings(html).index("3. Vývoj v období") < _headings(html).index(
        "4. Hodnoty po měřeních")
    # stabilní období: žádná změna nad MDC
    stable = block_data.highlights(report, {"period": {}, "overview": [], "goals": []},
                                   {"pocet": 3})
    assert stable["items"][0]["druh"] == "stabilni"


def test_skladatel_souhrnu_skryti_doporuceni_s_duvodem_a_fakta(org):  # noqa: F811
    d = _setup(org)
    report = _draft(d)
    url = reverse("report_compose", args=[report.pk])
    page = d["client"].get(url).content.decode()
    assert "souhrn za období 01.01.2026 – 30.06.2026" in page
    assert "Doporučení v období" in page and "Vývoj v období" in page
    assert "Připravenost" not in page          # bloky dne měření souhrn nenabízí

    def hide(*keys, reason=""):
        def change(composition):
            for e in composition:
                if e["blok"] in keys:
                    e["zap"], e["duvod"] = False, reason
            return composition
        return change

    # doporučení v období skrýt bez důvodu nejde
    page = d["client"].post(url, _form(report, hide("obdobi_doporuceni")), follow=True)
    assert "jen s důvodem" in page.content.decode()
    report.refresh_from_db()
    assert all(e["zap"] for e in report.composition if e["blok"] == "obdobi_doporuceni")
    # s důvodem ano; cíle a doporučení pak model nedostane
    d["client"].post(url, _form(report, hide("obdobi_doporuceni", "obdobi_cile",
                                             reason="Trenér doporučení řeší zvlášť.")))
    report.refresh_from_db()
    data = period.facts(report)
    assert "cile" not in data and "doporuceni_v_obdobi" not in data
    assert data["klicove_ukazatele"]
    html = services.render_html(report)
    assert "Doporučení v období" not in html and "Cíle</h2>" not in html
    detail = d["client"].get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Skryto: Doporučení v období – Trenér doporučení řeší zvlášť." in detail
    # souhrn vznikl ze starší skladby → sestavit znovu šablonou (bez modelu)
    assert "Souhrn je ze starší skladby" in detail and "Sestavit znovu šablonou" in detail
    d["client"].post(reverse("report_rewrite", args=[report.pk]), {"sablona": "1"})
    report.refresh_from_db()
    assert "Zařadit plyometrii" not in report.summary and "Cíle:" not in report.summary
    assert not services.summary_outdated(report)
    log = (AuditLog.objects.filter(object_type="Report", detail__has_key="skryto")
           .latest("pk"))
    assert log.detail["skryto"] == ["Doporučení v období: Trenér doporučení řeší zvlášť."]


def test_vlastni_graf_za_obdobi(org):  # noqa: F811
    d = _setup(org)
    _measure(org, d["subject"], d["protocol"], d["metric"], date(2025, 11, 1), 25.0)  # před obdobím
    report = _draft(d)
    pk = d["metric"].pk
    assert block_data.metric_choices(report) == [(pk, "Výška výskoku")]
    report.composition = blocks.add(report.composition, "vlastni_graf", blocks.PERIOD)
    entry = next(e for e in report.composition if e["blok"] == "vlastni_graf")
    entry["volby"].update(nadpis="Výskok v období", typ="vyvoj", ukazatele=[pk])
    report.save(update_fields=["composition"])
    context = services.report_context(report)
    block = next(b for b in context["blocks"] if b["blok"] == "vlastni_graf")
    assert block["data"]["title"] == "Výskok v období"
    # jen body z období: z 30 na 32 cm (listopadových 25 cm před obdobím se nepočítá)
    assert block["data"]["charts"][0]["caption"].startswith("zlepšení o 2,0 cm")
    # sloupce a profil patří ke dni měření – v souhrnu bez obsahu
    entry["volby"]["typ"] = "sloupce"
    assert block_data.custom_chart(report, context, entry["volby"]) is None


def test_sablona_souhrnu_v_editoru_a_nahled(org):  # noqa: F811
    d = _setup(org)
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    client = Client()
    client.force_login(admin)
    page = client.get(reverse("report_templates")).content.decode()
    assert "Souhrn za období" in page
    url = reverse("report_template_edit", args=[blocks.PERIOD, Audience.ATHLETE, d["sport"].pk])
    page = client.get(url).content.decode()
    assert "Pro sportovce – co se za období změnilo" in page and "Doporučení v období" in page
    client.post(url, {"akce": "predvolba:sportovec"})
    template = ReportTemplate.objects.get(kind=blocks.PERIOD, audience=Audience.ATHLETE)
    assert [e["blok"] for e in template.composition][:2] == ["obdobi_hlavicka", "hlavni_zpravy"]
    preview = client.get(reverse("report_template_preview",
                                 args=[blocks.PERIOD, Audience.ATHLETE, d["sport"].pk]))
    html = preview.content.decode()
    assert preview.status_code == 200 and "NÁHLED ŠABLONY" in html
    assert "Klíčové ukazatele za období" in html and "Hlavní zprávy" in html


def test_zivá_verze_souhrnu_v_portalu_a_nova_verze(org, settings):  # noqa: F811
    settings.EMAIL_HOST = ""
    d = _setup(org)
    report = _draft(d)
    report.composition = blocks.preset(blocks.PERIOD, "trener")
    report.save(update_fields=["composition"])
    services.release(report, user=d["lab"])
    report.refresh_from_db()
    web = report.rendered_web
    assert "data-ziva-zprava" in web and "zz-hero" in web and "3 měření" in web
    assert 'class="js-graf"' in web and "Vývoj v období" in web
    coach = User.objects.create(username="trener", organization=org, role=Role.COACH)
    Sharing.objects.create(subject=d["subject"], coach=coach, status=Sharing.Status.ACTIVE)
    portal = Client()
    portal.force_login(coach)
    page = portal.get(reverse("coach_report", args=[d["subject"].pk, report.pk])).content.decode()
    assert "data-ziva-zprava" in page and "Tisková podoba" in page
    # nová verze převezme skladbu
    newer = services.supersede(report, user=d["lab"])
    assert newer.composition == report.composition and newer.is_period


def test_navrh_skladby_od_modelu_u_souhrnu(org, monkeypatch):  # noqa: F811
    d = _setup(org)
    report = _draft(d)
    asked = []

    def fake_chat(messages, *, model=None, temperature=None, timeout=None):
        asked.append(messages)
        return llm.LLMReply(text=json.dumps({
            "zamer": "Trenérovi ukázat vývoj výskoku za půl roku.",
            "bloky": [{"blok": "obdobi_hlavicka", "proc": "Kdo a kdy."},
                      {"blok": "hlavni_zpravy", "proc": "To hlavní napřed."},
                      {"blok": "profil", "proc": "Profil dne."},
                      {"blok": "obdobi_vyvoj", "proc": "Trend.",
                       "popisek": "Výskok vzrostl z 30 na 32 cm."},
                      {"blok": "dolozka", "proc": "Doložka."}]}, ensure_ascii=False),
            model="test-model", seconds=1)

    monkeypatch.setattr(llm, "blocked_reason", lambda: "")
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    proposal.start(report, user=d["lab"])
    data = report.composition_proposal
    assert data["stav"] == proposal.DONE
    sent = json.loads(asked[0][1]["content"])
    assert sent["druh_zpravy"] == "Souhrn za období" and "klicove_ukazatele" in sent["fakta"]
    assert "profil" not in {b["blok"] for b in sent["knihovna"]}
    keys = [e["blok"] for e in data["skladba"]]
    assert keys[0] == "obdobi_hlavicka" and keys[-1] == "dolozka"
    assert "obdobi_doporuceni" in keys and "profil" not in keys        # povinné doplněno
    assert any("profil" in n for n in data["poznamky"])
    vyvoj = next(e for e in data["skladba"] if e["blok"] == "obdobi_vyvoj")
    assert vyvoj["volby"]["popisek"] == "Výskok vzrostl z 30 na 32 cm."
    proposal.accept(report, user=d["lab"])
    html = services.render_html(report)
    assert 'class="popisek-grafu">Výskok vzrostl z 30 na 32 cm.' in html
