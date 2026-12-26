"""
Testy napojení jazykového modelu.

Skutečný model v testech neběží – místo něj falešný server, který mluví
stejným protokolem jako Ollama (``/v1/chat/completions``). Ověřuje se
celá cesta včetně HTTP, a hlavně pojistky: když model napíše číslo, které
v datech není, nebo když neodpoví, zpráva vznikne ze šablony.
"""

import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apps.catalog.models import MetricDef, Protocol, ProtocolMetric, TestFamily
from apps.core.models import Organization, Role, User
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import facts, llm, narrative, services
from apps.rules.models import Rule, Severity
from apps.subjects.models import Sex, Subject
from tests.zpravy import Stranka, formular, podrobna


class FakeModel:
    """Falešný model: vrátí připravený text a zapamatuje si, co dostal."""

    def __init__(self):
        self.reply = "Výchozí odpověď."
        self.replies = []          # postupné odpovědi; po vyčerpání platí reply
        self.status = 200
        self.requests = []
        self.models = ["testovaci-model", "google/gemma-3-4b"]
        self.answered_by = ""      # co server uvede jako autora odpovědi
        self.extra_choice = {}     # např. finish_reason, reasoning_content (LM Studio)
        self.usage = {}

    def handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, "body": body,
                                      "auth": self.headers.get("Authorization")})
                text = fake.replies.pop(0) if fake.replies else fake.reply
                answer = {"choices": [{"message": {"content": text}}]}
                if fake.answered_by:
                    answer["model"] = fake.answered_by
                if fake.extra_choice:
                    answer["choices"][0].update(fake.extra_choice)
                    answer["choices"][0]["message"].update(fake.extra_choice.get("message", {}))
                if fake.usage:
                    answer["usage"] = fake.usage
                payload = json.dumps(answer)
                self.send_response(fake.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload.encode())

            def do_GET(self):
                fake.requests.append({"path": self.path, "auth": self.headers.get("Authorization")})
                payload = json.dumps({"data": [{"id": m} for m in fake.models]})
                self.send_response(fake.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload.encode())

            def log_message(self, *args):
                pass

        return Handler


@pytest.fixture
def model(settings, db):
    # db: výchozí model a čekání se čtou i z nastavení v aplikaci (AI zprávy → Modely).
    fake = FakeModel()
    server = ThreadingHTTPServer(("127.0.0.1", 0), fake.handler())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = f"http://127.0.0.1:{server.server_port}/v1"
    settings.LLM_MODEL = "testovaci-model"
    settings.LLM_TIMEOUT = 5
    yield fake
    server.shutdown()


@pytest.fixture
def mereni(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    subject = Subject.objects.create(organization=org, code="FTVS-0007",
                                     sex=Sex.FEMALE, birth_year=2001)
    metric = MetricDef.objects.create(code="ir_er_ratio", name="Poměr IR/ER",
                                      family=TestFamily.DYNAMOMETRY, unit="-", decimals=2)
    protocol = Protocol.objects.create(code="iso", name="Izokinetika",
                                       family=TestFamily.DYNAMOMETRY)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    session = TestSession.objects.create(organization=org, subject=subject,
                                         date=date(2026, 3, 1))
    run = ProtocolRun.objects.create(session=session, protocol=protocol)
    trial = Trial.objects.create(protocol_run=run, number=1)
    Measurement.objects.create(trial=trial, metric=metric, value=0.85)
    Rule.objects.create(
        code="ir_er", name="Poměr IR/ER", severity=Severity.MEDIUM,
        condition={"metric": "ir_er_ratio", "op": "<", "value": 1.0},
        finding_template="Poměr IR/ER {value_txt} je pod {threshold_txt}.",
        recommendation_template="Posílit zevní rotátory ramene.",
    )
    return user, session


# --- klient ----------------------------------------------------------------

def test_klient_mluvi_protokolem_openai(model):
    model.reply = "Ahoj."
    odpoved = llm.chat([{"role": "user", "content": "test"}])

    assert odpoved.text == "Ahoj."
    assert odpoved.model == "testovaci-model"
    assert model.requests[0]["path"] == "/v1/chat/completions"
    assert model.requests[0]["body"]["model"] == "testovaci-model"
    assert model.requests[0]["body"]["stream"] is False


def test_premysleni_nahlas_se_odstrani(model):
    model.reply = "<think>Tady model přemýšlí o 42 věcech.</think>\n\nVýsledný text."
    assert llm.chat([{"role": "user", "content": "x"}]).text == "Výsledný text."


def test_nedostupny_model_rekne_proc(settings, db):
    settings.LLM_BASE_URL = "http://127.0.0.1:9/v1"   # port, kde nic neběží
    settings.LLM_TIMEOUT = 2
    with pytest.raises(llm.LLMError, match="není dostupný"):
        llm.chat([{"role": "user", "content": "x"}])


def test_chyba_serveru_se_ohlasi(model):
    model.status = 500
    with pytest.raises(llm.LLMError, match="chybou 500"):
        llm.chat([{"role": "user", "content": "x"}])


# --- fakta -----------------------------------------------------------------

def test_fakta_obsahuji_jen_pseudonym(mereni):
    user, session = mereni
    services.build_draft(session, user=user)  # vyhodnotí pravidla
    data = facts.build(session, list(session.findings.all()), [])

    assert data["klient"]["kod"] == "FTVS-0007"
    assert "jmeno" not in json.dumps(data)
    assert data["klicove_metriky"][0]["hodnota"] == 0.85
    assert data["doporuceni_z_pravidel"] == ["Posílit zevní rotátory ramene."]


# --- skládání zprávy -------------------------------------------------------

def test_vypnuty_model_pouzije_sablonu(mereni, settings):
    settings.LLM_ENABLED = False
    user, session = mereni
    report = services.build_draft(session, user=user)

    assert report.llm_model == "šablona"
    assert "0,85" in report.summary


def test_verny_text_od_modelu_se_pouzije(mereni, model):
    model.reply = ("Sportovkyně FTVS-0007 má poměr IR/ER 0,85, tedy pod hodnotou 1,00.\n\n"
                   "Zjištění:\n• Poměr IR/ER 0,85 je pod 1,00.\n\n"
                   "Doporučení:\n• Posílit zevní rotátory ramene.")
    user, session = mereni
    report = services.build_draft(session, user=user)

    assert report.llm_model == "testovaci-model"
    assert report.summary.startswith("Sportovkyně FTVS-0007")
    assert "sestavil model" in report.generation_note


def test_vymyslene_cislo_text_odmitne(mereni, model):
    """Nejdůležitější pojistka: číslo, které v datech není, zprávu neprojde."""
    model.reply = "Poměr IR/ER 0,85 je pod 1,00; doporučujeme 12 týdnů posilování."
    user, session = mereni
    report = services.build_draft(session, user=user)

    assert report.llm_model == "šablona"
    assert "12" not in report.summary
    assert "odmítnut" in report.generation_note
    assert "12" in report.generation_note


def test_nedostupny_model_zpravu_nezastavi(mereni, settings):
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "http://127.0.0.1:9/v1"
    settings.LLM_TIMEOUT = 2
    user, session = mereni
    report = services.build_draft(session, user=user)

    assert report.llm_model == "šablona"
    assert "nepoužil" in report.generation_note
    assert "0,85" in report.summary


def test_model_dostane_pravidla_i_fakta(mereni, model):
    model.reply = "Poměr IR/ER 0,85 je pod 1,00."
    user, session = mereni
    services.build_draft(session, user=user)

    zpravy = model.requests[0]["body"]["messages"]
    assert zpravy[0]["role"] == "system"
    assert "Používej výhradně čísla" in zpravy[0]["content"]
    assert '"kod": "FTVS-0007"' in zpravy[1]["content"]


def test_kontrola_cisel_bere_i_fakta(mereni):
    """Čísla z faktů (např. datum, věk) jsou povolená, cizí ne."""
    user, session = mereni
    data = {"datum_mereni": "01. 03. 2026", "sportovec": {"vek": 25}}
    assert narrative.verify_numbers("Měřeno 01. 03. 2026, věk 25.", [], data) == []
    assert narrative.verify_numbers("Věk 26.", [], data) == ["26"]


@pytest.mark.parametrize("text,ocekavano", [
    ("Klient FTVS-0007 byl změřen.", []),          # kód není číslo
    ("Hodnota VO2max je v pořádku.", []),             # název metriky není číslo
    ("Změna −4,0 cm.", ["−4,0"]),                     # skutečná záporná hodnota ano
    ("Pokles o -3,2 cm.", ["-3,2"]),
])
def test_identifikatory_nejsou_cisla(text, ocekavano):
    assert narrative.verify_numbers(text, [], {}) == ocekavano


def test_seznam_modelu(model):
    assert llm.list_models() == ["testovaci-model", "google/gemma-3-4b"]


def test_llm_check_upozorni_na_spatny_nazev(model, settings, capsys):
    """Nejčastější chyba u LM Studia: název modelu nesedí s identifikátorem."""
    from django.core.management import call_command

    settings.LLM_MODEL = "gemma3:4b"     # název z Ollamy, v LM Studiu jiný
    call_command("llm_check")
    vystup = capsys.readouterr().out
    assert "google/gemma-3-4b" in vystup
    assert "v nabídce není" in vystup
    assert all(r["path"].endswith("/models") for r in model.requests)  # model se nevolal


def test_model_dostane_druhou_sanci(mereni, model):
    """Malý model občas něco dopočítá – po upozornění to obvykle opraví."""
    model.replies = ["Poměr IR/ER 0,85 je o 15 % pod hranicí 1,00.",
                     "Poměr IR/ER 0,85 je pod hranicí 1,00."]
    user, session = mereni
    report = services.build_draft(session, user=user)

    assert report.llm_model == "testovaci-model"
    assert report.summary == "Poměr IR/ER 0,85 je pod hranicí 1,00."
    assert "druhý pokus" in report.generation_note
    oprava = model.requests[1]["body"]["messages"][-1]["content"]
    assert "15" in oprava and "Nic nepočítej" in oprava


def test_prazdna_odpoved_kvuli_kontextu_rekne_co_nastavit(model):
    """LM Studio: přemýšlející model s malým kontextem vrátí prázdný „content“."""
    model.reply = ""
    model.extra_choice = {"finish_reason": "length",
                          "message": {"reasoning_content": "Nejdřív si projdu fakta…"}}
    model.usage = {"prompt_tokens": 4252}
    with pytest.raises(llm.LLMError, match="Context Length aspoň na 16384") as exc:
        llm.chat([{"role": "user", "content": "x"}])
    assert "4252" in str(exc.value)


def test_jen_premyslel_rekne_co_nastavit(model):
    model.reply = ""
    model.extra_choice = {"finish_reason": "stop", "message": {"reasoning": "Úvaha…"}}
    with pytest.raises(llm.LLMError, match="jen přemýšlel"):
        llm.chat([{"role": "user", "content": "x"}])


def test_prazdna_odpoved_se_nepouzije(mereni, model):
    model.reply = "   "
    user, session = mereni
    report = services.build_draft(session, user=user)
    assert report.llm_model == "šablona"
    assert "prázdný" in report.generation_note
    assert "0,85" in report.summary


# --- úpravy a návrh doporučení ---------------------------------------------

def test_diagnostik_muze_opravit_souhrn(mereni, settings):
    settings.LLM_ENABLED = False
    user, session = mereni
    report = services.build_draft(session, user=user)
    puvodni = report.summary

    problemy = services.save_edits(report, summary="Poměr IR/ER 0,85 je nízký.",
                                   custom_note="")
    report.refresh_from_db()
    assert problemy == []
    assert report.summary == "Poměr IR/ER 0,85 je nízký."
    assert report.summary_edited
    assert report.summary_generated == puvodni     # co napsal stroj, zůstává dohledatelné
    assert "Poměr IR/ER 0,85 je nízký." in services.render_html(report)
    assert "souhrn upravil diagnostik" in services.render_html(podrobna(report))


def test_uprava_s_cislem_mimo_data_se_ohlasi_ale_ulozi(mereni, settings):
    settings.LLM_ENABLED = False
    user, session = mereni
    report = services.build_draft(session, user=user)
    problemy = services.save_edits(report, summary="Poměr IR/ER 0,85, minule 0,97.",
                                   custom_note="")
    assert problemy == ["0,97"]
    report.refresh_from_db()
    assert "0,97" in report.summary


def test_vydanou_zpravu_nelze_upravit(mereni, settings):
    settings.LLM_ENABLED = False
    user, session = mereni
    report = services.release(services.build_draft(session, user=user), user=user)
    with pytest.raises(services.ReportError):
        services.save_edits(report, summary="jiný text", custom_note="")


def test_tlacitko_navrhu_neztrati_neulozene_upravy(mereni, model, client):
    model.reply = "Poměr IR/ER 0,85 je pod 1,00."
    user, session = mereni
    report = services.build_draft(session, user=user)
    client.force_login(user)

    # co je napsané, je uložené; návrh jen přibude do seznamu k zaškrtnutí
    page = Stranka(client, report)
    page.uprav("formular", pole="summary", summary="Opravený text, IR/ER 0,85.")
    page.uprav("formular", pole="custom_note", custom_note="Můj text.")
    model.reply = "• Dvakrát týdně rotace s gumou."
    stav = page.uprav("navrhnout")
    assert stav["summary"] == "Opravený text, IR/ER 0,85." and stav["custom_note"] == "Můj text."
    assert "Dvakrát týdně rotace s gumou." in stav["nabidka"]
    assert report.advice_offer["texty"] == ["Dvakrát týdně rotace s gumou."]
    assert "s gumou" not in page.zprava(upravy=False)      # do zprávy až zaškrtnutím


def test_zprava_uvede_model_ktery_skutecne_odpovedel(model):
    model.answered_by = "muse-glimmer-30b"
    assert llm.chat([{"role": "user", "content": "x"}]).model == "muse-glimmer-30b"


# --- cloudový model ve zkušebním provozu ------------------------------------------

def test_klic_se_posila_jen_kdyz_je_nastaveny(model, settings):
    settings.LLM_API_KEY = ""
    llm.chat([{"role": "user", "content": "Ahoj"}])
    assert model.requests[-1]["auth"] is None
    settings.LLM_API_KEY = "tajny-klic"
    llm.chat([{"role": "user", "content": "Ahoj"}])
    assert model.requests[-1]["auth"] == "Bearer tajny-klic"
    llm.list_models()
    assert model.requests[-1]["path"].endswith("/models")
    assert model.requests[-1]["auth"] == "Bearer tajny-klic"


def test_seznam_modelu_z_gemini_bez_predpony_a_bez_nechatovych(model):
    model.models = ["models/gemini-2.5-flash", "models/text-embedding-004", "models/imagen-3.0",
                    "models/gemini-2.5-flash-preview-tts", "models/gemini-2.0-flash"]
    assert llm.list_models() == ["gemini-2.5-flash", "gemini-2.0-flash"]


def test_odmitnuty_klic_rekne_proc(model, settings):
    settings.LLM_API_KEY = "spatny"
    model.status = 401
    with pytest.raises(llm.LLMError) as exc:
        llm.chat([{"role": "user", "content": "Ahoj"}])
    assert "LLM_API_KEY" in str(exc.value)


@pytest.mark.parametrize("url,remote", [
    ("http://localhost:1234/v1", False),
    ("http://127.0.0.1:11434/v1", False),
    ("http://10.0.0.5:1234/v1", False),
    ("http://192.168.1.20:11434/v1", False),
    ("http://ai-server:1234/v1", False),
    ("http://lmstudio.local/v1", False),
    ("https://generativelanguage.googleapis.com/v1beta/openai", True),
    ("https://api.openai.com/v1", True),
    ("http://8.8.8.8/v1", True),
])
def test_rozpozna_cloudovy_model(url, remote):
    assert llm.is_remote(url) is remote


def test_cloudovy_model_jen_ve_zkusebnim_provozu(settings, db):
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
    settings.DEMO_MODE = False
    assert not llm.is_enabled()
    assert "generativelanguage.googleapis.com" in llm.blocked_reason()
    with pytest.raises(llm.LLMError):
        llm.list_models()
    with pytest.raises(llm.LLMError):
        llm.chat([{"role": "user", "content": "Ahoj"}])
    # kontrola při startu to řekne
    from django.core.checks import run_checks

    assert any(m.id == "reports.W001" for m in run_checks())

    settings.DEMO_MODE = True
    assert llm.is_enabled() and not llm.blocked_reason()
    assert not any(m.id == "reports.W001" for m in run_checks())
    info = llm.describe()
    assert info["remote"] and info["host"] == "generativelanguage.googleapis.com"

    # lokální model mimo zkušební provoz nic neblokuje
    settings.DEMO_MODE = False
    settings.LLM_BASE_URL = "http://localhost:1234/v1"
    assert llm.is_enabled() and not llm.describe()["remote"]


def test_llm_check_rekne_ze_cloud_je_mimo_zkusebni_provoz_blokovany(settings, db, capsys):
    from django.core.management import call_command

    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
    settings.LLM_API_KEY = ""
    settings.DEMO_MODE = False
    call_command("llm_check")
    out = capsys.readouterr().out
    assert "Cloudový model" in out and "CHYBÍ" in out and "nepoužije" in out


def test_o_aplikaci_a_dalsi_nastaveni_rikaji_pravdu_o_modelu(settings, db):
    from django.test import Client

    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    client = Client()
    client.force_login(User.objects.create(username="spravce", organization=org, role=Role.ADMIN))
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"

    settings.DEMO_MODE = True
    html = client.get("/o-aplikaci/").content.decode()
    assert "cloudový model" in html and "AI běží lokálně" not in html
    page = client.get("/nastaveni/dalsi/")
    assert page.context["model"]["remote"] and "Běží mimo laboratoř" in page.content.decode()

    settings.DEMO_MODE = False
    html = client.get("/o-aplikaci/").content.decode()
    assert "AI běží lokálně" in html and "nepoužije" in html
    html = client.get("/nastaveni/dalsi/").content.decode()
    assert "nepoužije" in html and "zablokovaný" in html


def test_navrh_doporuceni_je_jen_nabidka(mereni, model):
    model.replies = ["Poměr IR/ER 0,85 je pod 1,00.",            # To hlavní
                     "Návrh:\n• Posílit zevní rotátory ramene po dobu 6 týdnů.\n"
                     "• Přeměřit po soustředění [1]."]           # návrh
    user, session = mereni
    report = services.build_draft(session, user=user)
    report.custom_note = "Bolest ramene řešit s fyzioterapeutem."
    report.save()

    navrh = services.suggest_recommendations(report)
    report.refresh_from_db()

    # vlastní text zůstal, návrh je po položkách v nabídce a do zprávy se sám nedostal
    assert report.custom_note == "Bolest ramene řešit s fyzioterapeutem."
    assert report.advice_offer == {"model": "testovaci-model", "texty": [
        "Posílit zevní rotátory ramene po dobu 6 týdnů.", "Přeměřit po soustředění."]}
    assert report.note_ai_model == ""
    assert "6 týdnů" not in services.render_html(report)
    assert navrh.unverified_numbers == ["6"]      # dávkování – k ověření, ne k zákazu
    prompt = model.requests[-1]["body"]["messages"][0]["content"]
    assert "NÁVRH doporučení" in prompt


def test_vybrany_navrh_je_ve_zprave_i_s_puvodem(mereni, model, client):
    model.reply = "• Posílit zevní rotátory ramene.\n• Zkrátit trénink."
    user, session = mereni
    report = services.build_draft(session, user=user)
    services.suggest_recommendations(report)
    client.force_login(user)
    page = client.get(f"/zpravy/{report.pk}/").content.decode()
    assert page.count(">návrh AI<") == 2

    data = formular(report)
    data["rada"].append("model:2")
    client.post(f"/zpravy/{report.pk}/", data)
    report.refresh_from_db()
    assert [a["text"] for a in report.advice] == ["Zkrátit trénink."]
    assert report.note_ai_model == "testovaci-model"
    services.release(report, user=user)
    html = services.render_html(report)
    assert "Zkrátit trénink." in html and "Posílit zevní rotátory ramene.\n" not in html
