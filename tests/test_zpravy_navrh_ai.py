"""
Návrh skladby od jazykového modelu: model navrhne bloky, pořadí, volby, u každého
bloku proč a věty pod grafy; aplikace návrh ověří (jen bloky a volby z knihovny,
povinné části zůstanou, ukazatele jen změřené, čísla ve větách pod grafy jen
z výsledků) a skladbu změní až přijetí metodikem. Souhrn napsaný ze starší
skladby aplikace ohlásí.
"""

import json
from datetime import timedelta

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import MetricDef
from apps.core.models import AuditLog, Role, User
from apps.reports import blocks, llm, proposal, services, web
from apps.reports.models import Audience, Report
from tests.test_zpravy_nove_bloky import _report, lab  # noqa: F401
from tests.test_zpravy_skladba import _form
from tests.zpravy import formular, podrobna


def _fake(monkeypatch, *replies):
    """Model vrací odpovědi postupně (poslední opakuje); vrací seznam dotazů."""
    asked, queue = [], list(replies)

    def fake_chat(messages, *, model=None, temperature=None, timeout=None):
        asked.append(messages)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return llm.LLMReply(text=text, model="test-model", seconds=2)

    monkeypatch.setattr(llm, "blocked_reason", lambda: "")
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    return asked


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _cmj():
    return MetricDef.objects.get(code="cmj_height").pk


def _navrh(**zmeny):
    data = {
        "zamer": "Zpráva pro trenéra o síle a výskoku.",
        "bloky": [
            {"blok": "hlavicka", "volby": {"podminky": False}, "proc": "Kdo a kdy."},
            {"blok": "hlavni_zpravy", "volby": {"pocet": 9}, "proc": "Nejdřív to hlavní."},
            {"blok": "profil", "volby": {"srovnani": "kosmos"}, "proc": "Silné a slabé stránky.",
             "popisek": "Výskok je silná stránka, síla slabší."},
            {"blok": "vymysleny", "proc": "Neexistuje."},
            {"blok": "vyvoj", "volby": {"max_grafu": 2}, "proc": "Výskok roste.",
             "popisek": "Výskok roste od ledna."},
            {"blok": "vlastni_graf", "volby": {"nadpis": "Výskok", "typ": "vyvoj",
                                               "ukazatele": [_cmj(), 99999]},
             "proc": "Vývoj výskoku zvlášť.", "popisek": "Výskok je teď 34,2 cm."},
            {"blok": "genetika", "proc": "Geny."},
            {"blok": "text", "volby": {"text": "Model si píše vlastní text."}},
            {"blok": "dolozka", "proc": "Doložka."},
        ],
        "vynechat": [{"blok": "nalezy", "proc": "Nálezy nejsou důležité."},
                     {"blok": "kvalita", "proc": "Pokusy se shodují."}],
    }
    data.update(zmeny)
    return data


def test_navrh_overi_bloky_volby_ukazatele_a_povinne_casti(lab, monkeypatch):  # noqa: F811
    report = _report(lab)
    before = list(report.composition)
    asked = _fake(monkeypatch, _navrh())
    proposal.start(report, user=lab["user"])
    data = report.composition_proposal
    assert data["stav"] == proposal.DONE and data["model"] == "test-model"
    # model dostal knihovnu, ukazatele klienta, fakta a pevná pravidla
    sent = json.loads(asked[0][1]["content"])
    assert {b["blok"] for b in sent["knihovna"]} >= {"profil", "vlastni_graf", "nalezy"}
    assert "text" not in {b["blok"] for b in sent["knihovna"]}
    assert {"id": _cmj(), "nazev": MetricDef.objects.get(pk=_cmj()).name} in sent["ukazatele"]
    assert "nalezy" in sent["fakta"] and "Povinné bloky" in asked[0][0]["content"]

    skladba = {e["blok"]: e for e in data["skladba"]}
    keys = [e["blok"] for e in data["skladba"]]
    assert keys[0] == "hlavicka" and keys[-1] == "dolozka"
    # povinné části doplnila aplikace (a zůstaly zapnuté, i když je model chtěl vynechat)
    assert {"nalezy", "doporuceni", "citace"} <= set(keys)
    assert all(skladba[k]["zap"] for k in ("nalezy", "doporuceni"))
    # neznámý blok pryč, blok bez obsahu pryč, vlastní text model nepíše
    assert "vymysleny" not in keys and "genetika" not in keys and "text" not in keys
    # volby přes kontrolu knihovny: počet oříznutý, neznámá hodnota = výchozí,
    # ukazatele jen změřené u klienta
    assert skladba["hlavni_zpravy"]["volby"]["pocet"] == 5
    assert skladba["profil"]["volby"]["srovnani"] == "norma"
    assert skladba["vlastni_graf"]["volby"]["ukazatele"] == [_cmj()]
    assert skladba["hlavicka"]["volby"]["podminky"] is False
    # důvody a věty pod grafy (bez čísel nebo s čísly z výsledků zůstaly)
    reasons = data["proc"]
    assert reasons[skladba["profil"]["id"]] == "Silné a slabé stránky."
    assert reasons[skladba["nalezy"]["id"]].startswith("Povinná část")
    assert skladba["profil"]["volby"]["popisek"] == "Výskok je silná stránka, síla slabší."
    assert skladba["vlastni_graf"]["volby"]["popis"] == "Výskok je teď 34,2 cm."
    notes = " ".join(data["poznamky"])
    assert "vymysleny" in notes and "nemá obsah" in notes and "povinná část" in notes
    assert data["vynechat"] == [{"blok": "kvalita", "nazev": "Kvalita měření",
                                 "proc": "Pokusy se shodují."}]
    # skladba zprávy se zatím nezměnila
    report.refresh_from_db()
    assert report.composition == before


def test_vety_pod_grafy_jen_s_cisly_z_vysledku(lab, monkeypatch):  # noqa: F811
    report = _report(lab)
    bad = _navrh()
    bad["bloky"][4]["popisek"] = "Výskok vzrostl o 12,7 cm."
    bad["bloky"][2]["popisek"] = "Výskok 34,2 cm je nejsilnější stránka."
    asked = _fake(monkeypatch, bad)
    proposal.start(report, user=lab["user"])
    # model dostal jednu šanci číslo opravit
    assert len(asked) == 2 and "12,7" in asked[1][-1]["content"]
    data = report.composition_proposal
    skladba = {e["blok"]: e for e in data["skladba"]}
    assert data["pokusu"] == 2
    assert skladba["vyvoj"]["volby"]["popisek"] == ""
    assert skladba["profil"]["volby"]["popisek"] == "Výskok 34,2 cm je nejsilnější stránka."
    assert any("12,7" in n and "Vývoj v čase" in n for n in data["poznamky"])


def test_spatny_json_a_chyba_modelu(lab, monkeypatch):  # noqa: F811
    report = _report(lab)
    asked = _fake(monkeypatch, "Tady je návrh: bloky profil a vývoj.", _navrh())
    proposal.start(report, user=lab["user"])
    assert len(asked) == 2 and report.composition_proposal["stav"] == proposal.DONE
    _fake(monkeypatch, "pořád žádný JSON")
    proposal.start(report, user=lab["user"])
    assert report.composition_proposal["stav"] == proposal.FAILED
    assert "JSON" in report.composition_proposal["chyba"]

    def down(messages, **kwargs):
        raise llm.LLMError("Model není dostupný.")

    monkeypatch.setattr(llm, "chat", down)
    proposal.start(report, user=lab["user"])
    assert report.composition_proposal["chyba"] == "Model není dostupný."


def test_skladatel_navrh_prijme_a_zahodi(lab, monkeypatch):  # noqa: F811
    report = podrobna(_report(lab))
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    _fake(monkeypatch, _navrh())
    page = client.post(url, {"akce": "navrhnout"}, follow=True).content.decode()
    assert "Návrh je hotový." in page and "Návrh od umělé inteligence" in page
    assert "Silné a slabé stránky." in page and "přidá" in page
    assert "Věta ke grafu: „Výskok roste od ledna.“" in page
    # odebere bloky, které model nenavrhl – jen ty, které by ve zprávě opravdu byly
    removed = page.split("Odebere:")[1].split("</ul>")[0]
    assert "Souhrn" in removed and "model ho nenavrhl" in removed
    assert "genetick" not in removed
    assert AuditLog.objects.filter(detail__navrh_skladby="test-model").exists()

    page = client.post(url, {"akce": "navrh_prijmout"}, follow=True).content.decode()
    assert "Návrh platí." in page and "přijato:" in page
    report.refresh_from_db()
    assert report.composition_source == "návrh modelu test-model"
    assert [e["blok"] for e in report.composition] == [
        e["blok"] for e in report.composition_proposal["skladba"]]
    assert AuditLog.objects.filter(detail__prijat_navrh="test-model").exists()
    # věty pod grafy jsou v tiskové zprávě i v živé verzi
    html = services.render_html(report)
    assert 'class="popisek-grafu">Výskok je silná stránka, síla slabší.' in html
    assert "Výskok roste od ledna." in html and "Výskok je teď 34,2 cm." in html
    assert "Výskok roste od ledna." in web.render(report, services.report_context(report))

    # další návrh zahodit: skladba zůstane
    accepted = list(report.composition)
    _fake(monkeypatch, _navrh(bloky=[{"blok": "hlavicka", "proc": "x"},
                                     {"blok": "kvalita", "proc": "Ukázat pokusy."}]))
    page = client.post(url, {"akce": "navrhnout"}, follow=True).content.decode()
    assert "Kvalita měření" in page and "Odebere:" in page
    client.post(url, {"akce": "navrh_zahodit"})
    report.refresh_from_db()
    assert report.composition == accepted
    assert report.composition_proposal["stav"] == proposal.DISCARDED
    # zahozený návrh už přijmout nejde
    page = client.post(url, {"akce": "navrh_prijmout"}, follow=True).content.decode()
    assert "už neplatí" in page and report.composition == accepted


def test_bez_modelu_u_vydane_zpravy_a_bez_opravneni(lab, monkeypatch):  # noqa: F811
    report = _report(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    assert "Návrh od umělé inteligence" not in client.get(url).content.decode()
    page = client.post(url, {"akce": "navrhnout"}, follow=True).content.decode()
    assert "Jazykový model není zapnutý" in page
    _fake(monkeypatch, _navrh())
    # bez oprávnění tvořit koncepty návrh nespustí
    reader = User.objects.create(username="vyzkumnik", organization=lab["org"],
                                 role=Role.RESEARCHER)
    response = _client(reader).post(url, {"akce": "navrhnout"})
    assert response.status_code in (403, 404)
    report.refresh_from_db()
    assert report.composition_proposal is None
    # vydaná zpráva se nemění
    Report.objects.filter(pk=report.pk).update(status=Report.Status.RELEASED)
    page = client.post(url, {"akce": "navrhnout"}, follow=True).content.decode()
    assert "Vydaná zpráva se nemění" in page


def test_beh_na_pozadi_stav_a_nedokonceny_navrh(lab, monkeypatch, settings):  # noqa: F811
    report = _report(lab)
    client = _client(lab["user"])
    _fake(monkeypatch, _navrh())
    settings.LLM_BACKGROUND = True
    proposal.start(report, user=lab["user"])   # vlákno se v testu nespustí (transakce)
    assert proposal.is_running(report)
    status = reverse("report_proposal_status", args=[report.pk])
    assert client.get(status).content.decode().endswith(" s")
    page = client.get(reverse("report_compose", args=[report.pk])).content.decode()
    assert "navrhuje části zprávy" in page
    # znovu spustit nejde, dokud běží
    page = client.post(reverse("report_compose", args=[report.pk]), {"akce": "navrhnout"},
                       follow=True).content.decode()
    assert "už části navrhuje" in page
    # vlákno doběhne
    proposal.run(report.pk)
    report.refresh_from_db()
    assert report.composition_proposal["stav"] == proposal.DONE
    assert client.get(status)["HX-Refresh"] == "true"
    # běh, který se nedokončil (restart aplikace), se ukáže jako chyba a jde zopakovat
    data = {**report.composition_proposal, "stav": proposal.RUNNING,
            "zacatek": (timezone.now() - timedelta(hours=3)).isoformat()}
    Report.objects.filter(pk=report.pk).update(composition_proposal=data)
    report.refresh_from_db()
    assert not proposal.is_running(report)
    assert "nedokončil" in proposal.state(report)["chyba"]


def test_souhrn_ze_starsi_skladby(lab, monkeypatch):  # noqa: F811
    report = podrobna(_report(lab))
    client = _client(lab["user"])
    detail = reverse("report_detail", args=[report.pk])
    url = reverse("report_compose", args=[report.pk])
    assert report.summary_skladba and not services.summary_outdated(report)

    # pořadí ani zobrazení tabulek fakta nemění
    def visual(composition):
        vysledky = next(e for e in composition if e["blok"] == "vysledky")
        vysledky["volby"]["jen_klicove"] = True
        composition.remove(vysledky)
        composition.insert(1, vysledky)
        return composition

    client.post(url, _form(report, visual))
    report.refresh_from_db()
    assert not services.summary_outdated(report)
    assert "data-stary-text" not in client.get(detail).content.decode()

    # vypnutý vývoj = jiná fakta pro model
    def hide(composition):
        next(e for e in composition if e["blok"] == "vyvoj")["zap"] = False
        return composition

    page = client.post(url, _form(report, hide), follow=True).content.decode()
    assert "Text zprávy vznikl, když měla jiné části." in page
    report.refresh_from_db()
    assert services.summary_outdated(report)
    assert "Od napsání textu se změnily části zprávy." in client.get(detail).content.decode()

    # metodik souhrn přepsal sám – upozornění zmizí
    services.save_edits(report, summary=report.summary + " Doplněno.", custom_note="")
    report.refresh_from_db()
    assert not services.summary_outdated(report)

    # nebo ho napíše znovu model podle dnešní skladby
    def show(composition):
        next(e for e in composition if e["blok"] == "vyvoj")["zap"] = True
        return composition

    client.post(url, _form(report, show))
    report.refresh_from_db()
    assert services.summary_outdated(report)
    _fake(monkeypatch, "Souhrn podle nové skladby.")
    services.rewrite_summary(report, model=None)
    report.refresh_from_db()
    assert report.summary == "Souhrn podle nové skladby." and not services.summary_outdated(report)


def test_bez_modelu_souhrn_znovu_sablonou(lab):  # noqa: F811
    report = podrobna(_report(lab))
    client = _client(lab["user"])
    detail = reverse("report_detail", args=[report.pk])
    url = reverse("report_compose", args=[report.pk])
    old_summary = report.summary

    def hide(composition):
        next(e for e in composition if e["blok"] == "vyvoj")["zap"] = False
        return composition

    client.post(url, _form(report, hide))
    page = client.get(detail).content.decode()
    assert "data-stary-text" in page and "sestavit znovu" in page
    assert "Napsat text znovu" not in page          # model není zapnutý
    page = client.post(reverse("report_rewrite", args=[report.pk]),
                       formular(report, sablona="1", summary=old_summary),
                       follow=True).content.decode()
    assert "Text je znovu sestavený z výsledků." in page and "data-stary-text" not in page
    report.refresh_from_db()
    assert report.llm_model == "šablona" and not services.summary_outdated(report)
    assert report.model_trials.filter(text=old_summary).exists()       # předchozí text v historii
    assert AuditLog.objects.filter(detail__souhrn_sablonou=True).exists()


def test_veta_pod_grafem_od_metodika_s_cislem_jen_upozorni(lab):  # noqa: F811
    report = _report(lab, "hlavicka", "profil", "nalezy", "doporuceni")
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])

    def caption(composition):
        next(e for e in composition if e["blok"] == "profil")["volby"]["popisek"] = (
            "Výskok 99,9 cm je výjimečný.")
        return composition

    page = client.post(url, _form(report, caption), follow=True).content.decode()
    assert "věta pod grafem obsahuje čísla" in page and "99,9" in page
    report.refresh_from_db()
    profil = next(e for e in report.composition if e["blok"] == "profil")
    assert profil["volby"]["popisek"] == "Výskok 99,9 cm je výjimečný."


def test_otisk_skladby_jen_z_toho_co_meni_fakta():
    base = blocks.default_composition()
    signature = blocks.facts_signature(base)

    def changed(block, **volby):
        composition = [dict(e, volby=dict(e["volby"])) for e in base]
        entry = next(e for e in composition if e["blok"] == block)
        if "zap" in volby:
            entry["zap"] = volby.pop("zap")
        entry["volby"].update(volby)
        return blocks.facts_signature(composition)

    assert changed("vyvoj", max_grafu=2, popisek="Věta.") == signature
    assert changed("vysledky", jen_klicove=True) == signature
    assert changed("vyvoj", cile=False) != signature
    assert changed("nalezy", zap=False) != signature
    assert changed("hlavicka", podminky=False) != signature
    with_plan = blocks.add(base, "akcni_plan", blocks.TESTING)
    assert blocks.facts_signature(with_plan) != signature


def test_data_bloku_se_nepletou_mezi_bloky_se_stejnym_id(lab):  # noqa: F811
    report = _report(lab, "hlavicka", "kvalita", "nalezy", "doporuceni", audience=Audience.ATHLETE)
    context = services.report_context(report)
    quality = blocks.block_content({"id": "b9", "blok": "kvalita", "volby": {}}, report, context)
    qr = blocks.block_content({"id": "b9", "blok": "qr", "volby": {}}, report, context)
    assert quality and "tests" in quality
    assert qr is None          # bez veřejné adresy QR nemá obsah – a nesmí dostat data kvality


def test_knihovna_rekne_modelu_volbu_se_kterou_blok_obsah_ma(lab, monkeypatch):  # noqa: F811
    report = _report(lab)
    context = services.report_context(report)
    real = blocks.block_content

    def only_group(entry, report, context):
        if entry["blok"] == "profil":
            return {"axes": [1]} if entry["volby"].get("srovnani") == "skupina" else None
        return real(entry, report, context)

    monkeypatch.setattr(blocks, "block_content", only_group)
    described = proposal._describe(blocks.BLOCKS["profil"], report, context)
    assert described["obsah_v_teto_zprave"] is False
    assert described["obsah_jen_s_volbou"] == {"srovnani": ["skupina"]}
    assert "proc_bez_obsahu" not in described
