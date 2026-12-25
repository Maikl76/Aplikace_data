"""
Hlas asistentky (12/2026): řeč na text, výklad toho, co bylo řečeno, a čtení nahlas.

Hlídá se, co bylo rozhodnuto: hlas je vypnutý, dokud se nezapne; v laboratoři se řeč
přepisuje v tomto počítači a nahrávka se neukládá; poslech je stálý, proto asistentka
reaguje jen na oslovení (v průvodci i na samostatný povel) a ostatní řeč zahodí – nevrací
ji, neukládá, neloguje; hlasem jde jen ovládat průvodce a nadiktovat otázku; mluvit smí
role laboratoře, portál ne.

Skutečné modely řeči se v testech nepoužívají (stovky MB, nejsou v repozitáři) – přepis
a hlas zastupují náhražky. Skutečný okruh zkouší ``manage.py pripravit_hlas`` a poslední
test tady, když modely na počítači jsou.
"""

import io
import json
import logging
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from apps.assistant import voice
from apps.assistant.models import AssistantQuestion
from apps.core.middleware import WRITE_ALLOWED_PREFIXES
from apps.core.models import Role
from tests.test_asistentka import _user, org  # noqa: F401  (fixtura: pracoviště)

ROOT = Path(__file__).resolve().parent.parent
CARD = ["Zpět", "Další", "Sportovec ještě není v aplikaci", "Ukončit průvodce"]
CLICK = ["Zpět", "Přeskočit", "Ukončit průvodce"]


def _wav(seconds=1.0, rate=voice.RATE, channels=1, width=2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(b"\x01\x02" * (int(seconds * rate) * channels * width // 2))
    return buffer.getvalue()


def _say(client, heard, monkeypatch, **fields):
    """Pošle úsek řeči; přepis zastoupí věta ``heard``."""
    monkeypatch.setattr(voice, "transcribe", lambda samples: heard)
    upload = io.BytesIO(_wav())
    upload.name = "rec.wav"
    return client.post(reverse("assistant_voice"), {"zvuk": upload, **fields})


@pytest.fixture
def local(settings, tmp_path):
    settings.VOICE_STT = "local"
    settings.VOICE_TTS = "piper"
    settings.VOICE_DIR = str(tmp_path / "hlas")
    settings.MEDIA_ROOT = str(tmp_path / "media")
    voice._models.clear()
    voice._failed.clear()
    voice._spoken.clear()
    yield settings
    voice._models.clear()
    voice._failed.clear()
    voice._spoken.clear()


# --- vypnuto, dokud se nezapne ---------------------------------------------------------

def test_hlas_je_vypnuty_dokud_se_nezapne(org, settings):  # noqa: F811
    assert (settings.VOICE_STT, settings.VOICE_TTS) == ("off", "off")
    _, client = _user(org, Role.LAB, "laborant")
    page = client.get(reverse("dashboard")).content.decode()
    assert "data-hlas-prepis" not in page and "asistentka-hlas.js" not in page
    assert "data-asist-ucho" not in page
    assert client.post(reverse("assistant_voice"), {"text": "Asistentko, další."}).status_code == 404
    assert client.post(reverse("assistant_speak"), {"text": "Dobrý den."}).status_code == 404
    assert client.get(reverse("assistant_voice_status")).status_code == 404
    settings.VOICE_STT, settings.VOICE_TTS = "cloud", "ano"          # neznámá hodnota = vypnuto
    assert (voice.stt_mode(), voice.tts_mode(), voice.enabled()) == ("off", "off", False)


def test_knihovny_pro_hlas_jsou_volitelne():
    """Bez hlasu se knihovny pro řeč neinstalují – aplikace na nich nesmí záviset."""
    for name in ("base.txt", "dev.txt"):
        text = (ROOT / "requirements" / name).read_text(encoding="utf-8")
        assert "whisper" not in text and "piper" not in text and "hlas.txt" not in text
    voice_requirements = (ROOT / "requirements" / "hlas.txt").read_text(encoding="utf-8")
    assert "faster-whisper" in voice_requirements and "piper-tts" in voice_requirements
    bat = (ROOT / "zapnout-hlas.bat").read_text()
    assert r"python -m pip install --quiet -r requirements\hlas.txt" in bat
    assert "python manage.py pripravit_hlas --zapnout" in bat
    assert "/hlas/" in (ROOT / ".gitignore").read_text(encoding="utf-8")      # modely nejsou v gitu


# --- výklad ----------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "situation", "expected"), [
    # povel průvodce bez oslovení: jen celá věta, jen když průvodce běží
    ("Další.", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Další"}),
    ("Tak další, prosím.", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Další"}),
    ("Zpět", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Zpět"}),
    ("Ukončit.", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Ukončit průvodce"}),
    ("Přeskočit", {"tour": True, "labels": CLICK}, {"kind": "button", "label": "Přeskočit"}),
    ("Pokračovat", {"tour": True, "labels": ["Pokračovat v průvodci", "Ukončit průvodce"]},
     {"kind": "button", "label": "Pokračovat v průvodci"}),
    ("Zopakuj to", {"tour": True, "labels": CARD}, {"kind": "repeat"}),
    # tlačítko řečené svým popiskem
    ("Sportovec není v aplikaci", {"tour": True, "labels": CARD},
     {"kind": "button", "label": "Sportovec ještě není v aplikaci"}),
    # krok, který je na uživateli, hlas neodklikne
    ("Další", {"tour": True, "labels": CLICK}, {"kind": "say", "text": voice.ON_YOU}),
    ("Zpět", {"tour": True, "labels": ["Další", "Ukončit průvodce"]},
     {"kind": "say", "text": "Tady už není kam zpět."}),
    # s oslovením platí i širší povely
    ("Asistentko, hotovo.", {"tour": True, "labels": ["Zpět", "Hotovo", "Ukončit průvodce"]},
     {"kind": "button", "label": "Hotovo"}),
    ("Asistentko, konec.", {"tour": True, "labels": CARD},
     {"kind": "button", "label": "Ukončit průvodce"}),
    ("Asistentko, další.", {}, {"kind": "say", "text": voice.NO_TOUR}),
    ("Hej asistentko, co teď?", {}, {"kind": "tab", "tab": "ted"}),
    ("Asistentko, zavři se.", {}, {"kind": "panel", "open": False}),
    ("Asistentko, vypni hlas.", {}, {"kind": "voice", "on": False}),
    ("Asistentko, nemluv.", {}, {"kind": "reading", "on": False}),
    ("Asistentko, čti nahlas.", {}, {"kind": "reading", "on": True}),
    ("Asistentko.", {}, {"kind": "listen"}),
    ("Asistentko, hm.", {}, {"kind": "say", "text": voice.NOT_UNDERSTOOD}),
    # otázka: s oslovením, nebo hned po něm; přeslech v oslovení nevadí
    ("Asistentko, jak založím účet kolegovi?", {},
     {"kind": "question", "text": "Jak založím účet kolegovi?"}),
    ("Asistenko, k čemu je MDC?", {}, {"kind": "question", "text": "K čemu je MDC?"}),
    ("Prosím tě asistentko, co teď?", {}, {"kind": "tab", "tab": "ted"}),
    # oslovení až za povelem
    ("Co teď, asistentko?", {}, {"kind": "tab", "tab": "ted"}),
    ("Další, asistentko.", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Další"}),
    ("Hej asistentko.", {}, {"kind": "listen"}),
    # přepis občas napíše jiný tvar – platí jen jako první slovo věty
    ("Asistentka, další.", {"tour": True, "labels": CARD}, {"kind": "button", "label": "Další"}),
    ("Jak založím účet kolegovi?", {"addressed": True},
     {"kind": "question", "text": "Jak založím účet kolegovi?"}),
    # nadiktovaná otázka čeká: ano / zrušit i bez oslovení
    ("Ano.", {"pending": True}, {"kind": "confirm"}),
    ("Zrušit", {"pending": True}, {"kind": "cancel"}),
    ("Ne", {"pending": True}, {"kind": "cancel"}),
    ("Asistentko, zrušit.", {"pending": True}, {"kind": "cancel"}),
    ("Asistentko, odeslat.", {"pending": True}, {"kind": "confirm"}),
])
def test_vyklad_toho_co_bylo_receno(text, situation, expected):
    result = voice.interpret(text, **situation)
    assert result.pop("heard") == text
    assert result == expected


@pytest.mark.parametrize(("text", "situation"), [
    ("Dneska je venku hezky a půjdeme běhat.", {"tour": True, "labels": CARD}),
    ("Další pokus bude lepší.", {"tour": True, "labels": CARD}),        # není to celá věta-povel
    ("Další.", {}),                                                      # průvodce neběží
    ("Hotovo!", {"tour": True, "labels": CARD}),                         # v laboratoři zní i jinak
    ("Konec.", {"tour": True, "labels": CARD}),
    ("Znovu!", {"tour": True, "labels": CARD}),
    ("Ne", {"tour": True, "labels": CARD}),                              # nic nečeká na potvrzení
    ("Ano.", {}),
    ("Jak založím účet kolegovi?", {}),                                  # otázka bez oslovení
    ("Řekl jsem to včera té nové asistentce.", {}),                      # oslovení až ke konci věty
    ("Naše asistentka má dovolenou do pátku.", {}),                      # mluví se o ní, ne k ní
    ("To je asistentka trenéra.", {}),
    ("Paní asistentka říkala, že přijde později.", {"tour": True, "labels": CARD}),
    ("Tohle už dneska nestihneme, asistentko.", {}),                     # oslovení patří na začátek
    # tlačítko jde říct popiskem jen celým (nebo skoro celým), ne jedním slovem ani kouskem
    ("Hotovo!", {"tour": True, "labels": ["Zpět", "Hotovo", "Ukončit průvodce"]}),
    ("V aplikaci.", {"tour": True, "labels": CARD}),
    ("Sportovec.", {"tour": True, "labels": CARD}),
    ("", {}),
    ("…", {}),
])
def test_neoslovena_rec_se_zahodi(text, situation):
    """Bez oslovení a mimo povel průvodce se nevrací nic – ani to, co bylo slyšet."""
    assert voice.interpret(text, **situation) == {"kind": "none"}


def test_pruvodce_hlasem_jen_ten_na_ktery_ucet_smi(org):  # noqa: F811
    admin, _ = _user(org, Role.ADMIN, "spravce")
    laborant, _ = _user(org, Role.LAB, "laborant")
    for text, key in (("Asistentko, proveď mě nastavením pracoviště.", "pracoviste"),
                      ("Asistentko, proveď mě testovacím dnem.", "den"),
                      ("Asistentko, průvodce novým pravidlem.", "pravidlo"),
                      ("Asistentko, proveď mě přípravou genu.", "gen"),
                      ("Asistentko, proveď mě genetikou klienta.", "klient"),
                      ("Asistentko, spusť import.", "import")):
        result = voice.interpret(text, user=admin)
        assert (result["kind"], result["key"]) == ("tour", key), text
    # laborant nastavení pracoviště nemá → dostane nabídku svých průvodců
    assert voice.interpret("Asistentko, proveď mě nastavením pracoviště.", user=laborant)["kind"] == "tab"
    assert voice.interpret("Asistentko, proveď mě testovacím dnem.", user=laborant)["key"] == "den"
    assert voice.interpret("Asistentko, proveď mě.", user=admin) == {
        "kind": "tab", "tab": "pruvodci", "heard": "Asistentko, proveď mě."}
    # „spusť něco“, co průvodce není, je otázka – ne povel
    assert voice.interpret("Asistentko, spusť zálohu databáze.", user=admin)["kind"] == "question"


def test_popisky_tlacitek_z_prohlizece_se_jen_porovnavaji():
    """Popisky posílá prohlížeč: berou se jen krátké texty a vrátit jde jen jeden z nich."""
    assert voice._labels(json.dumps(CARD)) == CARD
    assert voice._labels("není json") == [] and voice._labels('{"a": 1}') == []
    assert voice._labels(json.dumps(["x" * 200])) == ["x" * 60]
    assert len(voice._labels(json.dumps([str(i) for i in range(40)]))) == voice.MAX_LABELS
    result = voice.interpret("Další", tour=True, labels=json.dumps(["Smazat vše", "Ukončit průvodce"]))
    assert result["kind"] == "say"                                # „Další“ na kartě není
    assert voice.interpret("Smazat vše", tour=True, labels=["Smazat vše"]) == {
        "kind": "button", "label": "Smazat vše", "heard": "Smazat vše"}


def test_otazka_se_zkrati_na_povolenou_delku(monkeypatch):
    from apps.assistant import answer

    result = voice.interpret("Asistentko, " + "proč " * 200)
    assert result["kind"] == "question" and len(result["text"]) <= answer.MAX_QUESTION
    assert len(result["heard"]) <= 200
    # delší text z prohlížeče se zkrátí dřív, než se vykládá
    assert len(voice.interpret("Asistentko, " + "a" * 5000 + " b")["text"]) <= voice.MAX_TEXT
    monkeypatch.setattr(answer, "MAX_QUESTION", 20)
    assert len(voice.interpret("Asistentko, " + "proč " * 200)["text"]) == 20


def test_nadiktovana_otazka_se_sama_neodesila():
    """Rozhodnuto 12/2026: otázka z hlasu čeká na „ano“ nebo na tlačítko – žádný odpočet."""
    script = (ROOT / "static" / "js" / "asistentka-hlas.js").read_text(encoding="utf-8")
    assert script.count("submitQuestion()") == 2                 # definice a jediné volání: po „ano“
    assert 'case "confirm": if (question) submitQuestion(); break;' in script
    assert "Odešlu za" not in script and "COUNTDOWN" not in script
    # prohlížeč serveru říká, že otázka čeká – jen tehdy platí samotné „ano“ / „zrušit“
    assert 'form.append("ceka", question ? "1" : "0")' in script
    assert voice.interpret("Ano.") == {"kind": "none"}
    assert voice.interpret("Ano.", pending=True)["kind"] == "confirm"


# --- přepis: jen v tomto počítači, nic se neukládá -------------------------------------

def test_neoslovena_rec_se_nevraci_neuklada_ani_neloguje(org, local, monkeypatch, caplog):  # noqa: F811
    _, client = _user(org, Role.LAB, "laborant")
    caplog.set_level(logging.DEBUG)
    heard = "Petr Dvořák dneska skočil třicet jedna centimetrů."
    response = _say(client, heard, monkeypatch, pruvodce="1", tlacitka=json.dumps(CARD))
    assert response.status_code == 200 and response.json() == {"kind": "none"}
    assert "Dvořák" not in response.content.decode() and "Dvořák" not in caplog.text
    assert AssistantQuestion.objects.count() == 0
    assert not Path(local.MEDIA_ROOT).exists() or not any(Path(local.MEDIA_ROOT).rglob("*"))
    assert not Path(local.VOICE_DIR).exists()                     # ani nahrávka, ani nic jiného

    # oslovení projde – a ani otázka se neuloží, dokud ji prohlížeč neodešle jako dotaz
    response = _say(client, "Asistentko, jak založím účet kolegovi?", monkeypatch)
    assert response.json() == {"kind": "question", "text": "Jak založím účet kolegovi?",
                               "heard": "Asistentko, jak založím účet kolegovi?"}
    assert AssistantQuestion.objects.count() == 0


def test_situace_z_prohlizece(org, local, monkeypatch):  # noqa: F811
    _, client = _user(org, Role.LAB, "laborant")
    assert _say(client, "Další.", monkeypatch).json() == {"kind": "none"}       # průvodce neběží
    assert _say(client, "Další.", monkeypatch, pruvodce="1", tlacitka=json.dumps(CARD)).json() == {
        "kind": "button", "label": "Další", "heard": "Další."}
    assert _say(client, "K čemu je MDC?", monkeypatch, osloveno="1").json()["kind"] == "question"
    assert _say(client, "Zrušit.", monkeypatch, ceka="1").json()["kind"] == "cancel"
    assert _say(client, "Ano.", monkeypatch, ceka="1").json()["kind"] == "confirm"
    assert _say(client, "Ano.", monkeypatch).json() == {"kind": "none"}          # nic nečeká → nic
    assert _say(client, "Zrušit.", monkeypatch).json() == {"kind": "none"}


@pytest.mark.parametrize(("audio", "why"), [
    (b"", "chybí"),
    (b"tohle neni zvuk", "není zvuk WAV"),
    (_wav(rate=44100), "16 kHz"),
    (_wav(channels=2), "16 kHz"),
    (_wav(width=1), "16 kHz"),
    (_wav(seconds=0.1), "moc krátká"),
    (_wav(seconds=voice.MAX_SECONDS + 1), "moc dlouhá"),
    (_wav(seconds=voice.MAX_SECONDS + 0.1), "moc dlouhá"),          # vejde se do bajtů, ne do sekund
    # poškozené soubory, na které knihovna wave odpovídá jinou výjimkou než wave.Error
    (_wav()[:16] + (40).to_bytes(4, "little") + _wav()[20:], "není zvuk WAV"),          # lživá délka hlavičky
    (_wav()[:36] + b"LIST" + (0xFFFFFF00).to_bytes(4, "little") + _wav()[36:], "není zvuk WAV"),
])
def test_zvuk_musi_byt_to_co_posila_prohlizec(org, local, monkeypatch, audio, why):  # noqa: F811
    _, client = _user(org, Role.LAB, "laborant")
    called = []
    monkeypatch.setattr(voice, "transcribe", lambda samples: called.append(1) or "Asistentko, další.")
    upload = io.BytesIO(audio)
    upload.name = "rec.wav"
    response = client.post(reverse("assistant_voice"), {"zvuk": upload} if audio else {})
    assert response.status_code == 400 and why in response.json()["chyba"]
    assert not called                                             # k přepisu se vůbec nedostane


def test_velka_nahravka_se_odmitne_driv_nez_se_zacne_cist(org, local, monkeypatch):  # noqa: F811
    """Tělo větší než povolený úsek řeči se vůbec nečte – nedostane se ani do dočasného souboru."""
    from django.core.files.uploadhandler import TemporaryFileUploadHandler

    _, client = _user(org, Role.LAB, "laborant")
    monkeypatch.setattr(voice, "transcribe", lambda samples: pytest.fail("k přepisu nesmí dojít"))
    monkeypatch.setattr(TemporaryFileUploadHandler, "new_file",
                        lambda *args, **kwargs: pytest.fail("nahrávka šla do dočasného souboru"))
    upload = io.BytesIO(b"RIFF" + b"\x00" * (4 * 1024 * 1024))
    upload.name = "rec.wav"
    response = client.post(reverse("assistant_voice"), {"zvuk": upload})
    assert response.status_code == 400 and "moc dlouhá" in response.json()["chyba"]
    from django.conf import settings

    # přijatý zvuk zůstává v paměti (větší soubory by Django odkládal na disk)
    assert voice.MAX_BYTES + voice.FORM_OVERHEAD < settings.FILE_UPLOAD_MAX_MEMORY_SIZE


def test_zvuk_se_cte_v_pameti():
    with pytest.raises(voice.BadAudio, match="moc dlouhá"):             # velikost se hlídá dřív než obsah
        voice.read_wav(b"x" * (voice.MAX_BYTES + 1))
    assert len(_wav(seconds=voice.MAX_SECONDS)) <= voice.MAX_BYTES       # nejdelší povolený úsek projde
    assert len(voice.read_wav(_wav(seconds=voice.MAX_SECONDS))) == voice.RATE * voice.MAX_SECONDS
    assert len(voice.read_wav(_wav(seconds=0.5) + b"\x07")) == voice.RATE // 2      # useknutý vzorek navíc
    odd = _wav(seconds=0.5)[:44 + voice.RATE - 1]                                   # data končí v půlce vzorku
    assert len(voice.read_wav(odd)) == voice.RATE // 2 - 1
    samples = voice.read_wav(_wav(seconds=0.5))
    assert len(samples) == voice.RATE // 2 and str(samples.dtype) == "float32"
    assert abs(float(samples[0]) - 0x0201 / 32768) < 1e-6
    import numpy as np

    assert len(voice.to_rate(np.zeros(22050, dtype=np.float32), 22050)) == voice.RATE
    assert voice.to_rate(samples, voice.RATE) is samples


def test_prepis_cesky_bez_docasnych_souboru(local, monkeypatch):
    """Whisper dostane vzorky z paměti, češtinu a filtr ticha; úsek „bez řeči“ se nebere."""
    seen = {}

    class Model:
        def transcribe(self, audio, **options):
            seen.update(options, audio=audio)
            return iter([SimpleNamespace(text=" Asistentko, ", no_speech_prob=0.1, avg_logprob=-0.2),
                         SimpleNamespace(text="titulky vytvořil", no_speech_prob=0.9, avg_logprob=-1.6),
                         SimpleNamespace(text="další.", no_speech_prob=0.7, avg_logprob=-0.3)]), None

    monkeypatch.setattr(voice, "_whisper", lambda: Model())
    samples = voice.read_wav(_wav())
    assert voice.transcribe(samples) == "Asistentko, další."
    assert seen["audio"] is samples and seen["language"] == "cs" and seen["vad_filter"] is True
    assert seen["condition_on_previous_text"] is False and seen["initial_prompt"] == voice.WHISPER_PROMPT


def test_slovnik_prepisu_neobsahuje_osloveni_ani_povely():
    """Co je ve slovníku, umí si model v šumu domyslet – oslovení ani povel z něj vzniknout nesmí."""
    words = voice.plain(voice.WHISPER_PROMPT).split()
    assert voice._wake(words) == -1 and not any(word.startswith(voice.WAKE) for word in words)
    spoken = set(voice.BARE) | set().union(*(phrases for _, phrases in voice.ACTIONS))
    for size in (1, 2, 3):
        for start in range(len(words) - size + 1):
            assert " ".join(words[start:start + size]) not in spoken
    # ozvěna celého slovníku ani jeho začátku nic neudělá, ani když běží průvodce
    for echo in (voice.WHISPER_PROMPT, "Průvodce.", "Průvodce, testovací den.", "Zpráva, pravidlo."):
        assert voice.interpret(echo, tour=True, labels=CARD) == {"kind": "none"}, echo


def test_modely_se_berou_jen_z_disku(local, monkeypatch):
    """Model řeči i hlas se načtou ze složky VOICE_DIR; za běhu se nic nestahuje."""
    import sys

    made = {}

    class WhisperModel:
        def __init__(self, path, **options):
            made["whisper"] = (path, options)

    class PiperVoice:
        @staticmethod
        def load(path):
            made["piper"] = path
            return "hlas"

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setitem(sys.modules, "piper_tts", SimpleNamespace(PiperVoice=PiperVoice))
    monkeypatch.setattr(voice, "_installed", lambda module: True)
    whisper = voice.whisper_path()
    whisper.mkdir(parents=True)
    (whisper / "model.bin").write_bytes(b"x")
    piper = voice.piper_path()
    piper.parent.mkdir(parents=True)
    piper.write_bytes(b"x")
    Path(f"{piper}.json").write_text("{}", encoding="utf-8")
    local.WHISPER_THREADS = 3

    model = voice._whisper()
    path, options = made["whisper"]
    assert path == str(whisper) and str(local.VOICE_DIR) in path          # složka, ne název ke stažení
    assert options["local_files_only"] is True and options["device"] == "cpu"
    assert options["cpu_threads"] == 3
    assert voice._whisper() is model                                      # podruhé se nenačítá
    assert voice._piper() == "hlas" and made["piper"] == str(piper)
    local.WHISPER_THREADS = 0
    assert 1 <= voice._threads() <= 4                                     # nezabere celý počítač


def test_rezim_prohlizece_posila_jen_text(org, settings, monkeypatch):  # noqa: F811
    """Zkušební provoz: řeč rozpoznal prohlížeč; aplikace dostane text a nic nepřepisuje."""
    settings.VOICE_STT, settings.VOICE_TTS = "browser", "browser"
    monkeypatch.setattr(voice, "transcribe", lambda samples: pytest.fail("v režimu prohlížeče se nepřepisuje"))
    _, client = _user(org, Role.LAB, "laborant")
    url = reverse("assistant_voice")
    assert client.post(url, {"text": "Asistentko, co teď?"}).json()["kind"] == "tab"
    assert client.post(url, {"text": "Dneska je hezky."}).json() == {"kind": "none"}
    assert client.post(url, {"text": "Asistentko, " + "a " * 600}).status_code == 200
    assert client.post(reverse("assistant_speak"), {"text": "Dobrý den."}).status_code == 404
    page = client.get(reverse("dashboard")).content.decode()
    assert 'data-hlas-prepis="browser"' in page and "servery jeho výrobce" in page
    assert "smyšlenými daty" in page and "na kterém aplikace běží" not in page


# --- kdo smí mluvit --------------------------------------------------------------------

def test_mluvit_smi_laborator_portal_ne(org, local, monkeypatch):  # noqa: F811
    assert "/asistentka/hlas/".startswith(WRITE_ALLOWED_PREFIXES)
    for role in (Role.ADMIN, Role.LAB, Role.METHODOLOGIST, Role.RESEARCHER):
        _, client = _user(org, role, f"ucet-{role}")
        assert _say(client, "Asistentko, co teď?", monkeypatch).json()["kind"] == "tab", role
        assert client.get(reverse("assistant_voice_status")).status_code == 200
    from django.test import Client, RequestFactory

    from apps.assistant import views

    factory = RequestFactory()
    for role in (Role.COACH, Role.ATHLETE):
        user, client = _user(org, role, f"ucet-{role}")
        assert _say(client, "Asistentko, co teď?", monkeypatch).status_code in (302, 403), role
        assert client.post(reverse("assistant_speak"), {"text": "Dobrý den."}).status_code in (302, 403)
        assert client.get(reverse("assistant_voice_status")).status_code in (302, 403)
        # pojistka je i přímo u pohledů – nespoléhá jen na to, že portál do laboratoře nepustí
        for view, request in ((views.voice, factory.post("/asistentka/hlas/", {"text": "x"})),
                              (views.speak, factory.post("/asistentka/hlas/cteni/", {"text": "x"})),
                              (views.voice_status, factory.get("/asistentka/hlas/stav/"))):
            request.user = user
            assert view(request).status_code == 403, (role, view.__name__)

    assert Client().post(reverse("assistant_voice"), {"text": "x"}).status_code == 302
    assert Client().get(reverse("assistant_voice")).status_code == 302
    _, client = _user(org, Role.LAB, "laborant")
    assert client.get(reverse("assistant_voice")).status_code == 405        # jen POST
    # průvodce hlasem: jen ten, na kterého má přihlášený účet oprávnění
    wanted = "Asistentko, proveď mě nastavením pracoviště."
    assert _say(client, wanted, monkeypatch).json()["kind"] == "tab"
    _, admin = _user(org, Role.ADMIN, "spravce-hlas")
    assert _say(admin, wanted, monkeypatch).json() == {"kind": "tour", "key": "pracoviste", "heard": wanted}


# --- čtení nahlas ----------------------------------------------------------------------

class _Voice:
    """Náhražka hlasu: zapíše pár vzorků a pamatuje si, co četla."""

    def __init__(self):
        self.read = []

    def synthesize_wav(self, text, wav):
        self.read.append(text)
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(22050)
        wav.writeframes(b"\x00\x01" * 2205)


def test_cteni_nahlas_mistnim_hlasem(org, local, monkeypatch):  # noqa: F811
    spoken = _Voice()
    monkeypatch.setattr(voice, "_piper", lambda: spoken)
    _, client = _user(org, Role.LAB, "laborant")
    url = reverse("assistant_speak")
    response = client.post(url, {"text": "Klikněte na <b>Další</b> → otevře se „den“ · hotovo…"})
    assert response.status_code == 200 and response["Content-Type"] == "audio/wav"
    assert response["Cache-Control"] == "no-store"
    with wave.open(io.BytesIO(response.content), "rb") as audio:
        assert audio.getframerate() == 22050 and audio.getnframes() == 2205
    assert spoken.read == ["Klikněte na Další, otevře se den, hotovo."]
    client.post(url, {"text": "Klikněte na <b>Další</b> → otevře se „den“ · hotovo…"})
    assert len(spoken.read) == 1                                  # krok se opakuje – z paměti
    assert client.post(url, {"text": "  "}).status_code == 400
    long_text = "První věta je tady. " + "Další věta je taky dlouhá a něco říká. " * 40
    client.post(url, {"text": long_text})
    assert len(spoken.read[-1]) <= voice.MAX_SPEAK + 30 and spoken.read[-1].endswith("Zbytek je na obrazovce.")
    assert client.get(url).status_code == 405
    for number in range(voice.KEEP_SPOKEN + 5):                   # paměť přečteného neroste donekonečna
        voice.synthesize(f"Krok číslo {number}.")
    assert len(voice._spoken) == voice.KEEP_SPOKEN and "Krok číslo 0." not in voice._spoken
    local.VOICE_TTS = "browser"                                   # čte prohlížeč – server nečte
    assert client.post(url, {"text": "Dobrý den."}).status_code == 404


# --- připravenost ----------------------------------------------------------------------

def test_kdyz_chybi_model_rekne_co_s_tim(org, local, monkeypatch):  # noqa: F811
    monkeypatch.setattr(voice, "_installed", lambda module: True)
    _, client = _user(org, Role.ADMIN, "spravce")
    info = client.get(reverse("assistant_voice_status")).json()
    assert info["pripraveno"] is False and info["nacitam"] is False
    assert "Chybí model řeči" in info["problem"] and "Chybí hlas" in info["problem"]
    assert "zapnout-hlas.bat" in info["problem"]
    upload = io.BytesIO(_wav())
    upload.name = "rec.wav"
    response = client.post(reverse("assistant_voice"), {"zvuk": upload})
    assert response.status_code == 503 and "zapnout-hlas.bat" in response.json()["chyba"]
    response = client.post(reverse("assistant_speak"), {"text": "Dobrý den."})
    assert response.status_code == 503 and "Chybí hlas" in response.json()["chyba"]
    # hlas potřebuje model i jeho nastavení (.onnx.json) – jeden bez druhého nestačí
    piper = voice.piper_path()
    piper.parent.mkdir(parents=True)
    piper.write_bytes(b"x")
    assert "Chybí hlas" in voice.piper_missing()
    Path(f"{piper}.json").write_text("{}", encoding="utf-8")
    assert voice.piper_missing() == ""
    monkeypatch.setattr(voice, "_installed", lambda module: False)
    assert "Chybí knihovna" in client.get(reverse("assistant_voice_status")).json()["problem"]


def test_zkusebni_provoz_modely_nepotrebuje(org, settings, monkeypatch):  # noqa: F811
    """Když řeč rozpoznává a čte prohlížeč, chybějící knihovny a modely nevadí."""
    settings.VOICE_STT = "browser"
    settings.VOICE_TTS = "browser"
    monkeypatch.setattr(voice, "_installed", lambda module: False)
    assert voice.stt_problem() == "" and voice.tts_problem() == ""
    _, client = _user(org, Role.LAB, "laborant")
    assert client.get(reverse("assistant_voice_status")).json() == {
        "prepis": "browser", "cteni": "browser", "pripraveno": True, "nacitam": False, "problem": ""}
    settings.VOICE_TTS = "piper"                                  # čte místní hlas: ten chybět nesmí
    assert "piper-tts" in client.get(reverse("assistant_voice_status")).json()["problem"]
    assert "faster-whisper" not in client.get(reverse("assistant_voice_status")).json()["problem"]


def test_modely_se_nacitaji_na_pozadi_a_selhani_se_rekne(local, monkeypatch):
    monkeypatch.setattr(voice, "whisper_missing", lambda: "")
    monkeypatch.setattr(voice, "piper_missing", lambda: "")
    monkeypatch.setattr(voice, "_whisper", lambda: voice._models.setdefault("whisper", object()))

    def broken():
        raise RuntimeError("soubor hlasu je poškozený")

    monkeypatch.setattr(voice, "_piper", broken)
    info = voice.warm_up()
    assert info["nacitam"] is True and info["pripraveno"] is False
    for thread in list(voice._loading.values()):
        thread.join(timeout=5)
    info = voice.warm_up()
    assert info["nacitam"] is False and info["pripraveno"] is False          # ne donekonečna „načítám“
    assert "Hlas pro čtení se nepodařilo načíst" in info["problem"] and "poškozený" in info["problem"]
    voice._failed.clear()
    monkeypatch.setattr(voice, "_piper", lambda: voice._models.setdefault("piper", object()))
    voice.warm_up()
    for thread in list(voice._loading.values()):
        thread.join(timeout=5)
    assert voice.warm_up() == {"prepis": "local", "cteni": "piper", "pripraveno": True,
                               "nacitam": False, "problem": ""}


# --- stránka ---------------------------------------------------------------------------

def test_stranka_nese_nastaveni_hlasu(org, local):  # noqa: F811
    _, client = _user(org, Role.LAB, "laborant")
    page = client.get(reverse("dashboard")).content.decode()
    for part in ('data-hlas-prepis="local"', 'data-hlas-cteni="piper"',
                 f'data-hlas-url="{reverse("assistant_voice")}"',
                 f'data-hlas-cteni-url="{reverse("assistant_speak")}"',
                 f'data-hlas-stav-url="{reverse("assistant_voice_status")}"',
                 "js/asistentka-hlas.js", "js/asistentka-mikrofon.js", "data-asist-ucho hidden",
                 "data-asist-hlas-cteni", "v počítači, na kterém aplikace běží", "žádná cizí služba",
                 "Nahrávka se neukládá"):
        assert part in page, part
    assert "servery jeho výrobce" not in page
    local.VOICE_TTS = "off"                                       # bez čtení není ani přepínač čtení
    assert "data-asist-hlas-cteni" not in client.get(reverse("dashboard")).content.decode()
    # portál hlas (ani asistentku) nemá
    _, coach = _user(org, Role.COACH, "trener")
    assert "asistentka-hlas.js" not in coach.get(reverse("coach_home")).content.decode()


# --- příkaz pro počítač laboratoře -----------------------------------------------------

def test_pripravit_hlas_zapne_v_env(settings, tmp_path, monkeypatch, capsys):
    settings.BASE_DIR = tmp_path
    settings.VOICE_DIR = str(tmp_path / "hlas")
    env = tmp_path / ".env"
    env.write_text("DJANGO_DEBUG=True\nVOICE_TTS=off\n", encoding="utf-8")
    monkeypatch.setattr(voice, "_installed", lambda module: True)
    downloaded = []
    from apps.assistant.management.commands import pripravit_hlas

    monkeypatch.setattr(pripravit_hlas.Command, "_whisper", lambda self: downloaded.append("whisper"))
    monkeypatch.setattr(pripravit_hlas.Command, "_piper", lambda self: downloaded.append("piper"))
    monkeypatch.setattr(pripravit_hlas.Command, "_trial", lambda self: downloaded.append("zkouška"))
    call_command("pripravit_hlas", "--zapnout")
    assert downloaded == ["whisper", "piper", "zkouška"]
    text = env.read_text(encoding="utf-8")
    assert "VOICE_STT=local" in text and "VOICE_TTS=piper" in text and "VOICE_TTS=off" not in text
    assert text.startswith("DJANGO_DEBUG=True\n") and "# Hlas asistentky" in text
    # podruhé nic nepřepíše; hodnotu, kterou si někdo nastavil jinak, nechá
    env.write_text("VOICE_STT=browser\nVOICE_TTS=piper\n", encoding="utf-8")
    call_command("pripravit_hlas", "--zapnout", "--bez-zkousky")
    assert env.read_text(encoding="utf-8") == "VOICE_STT=browser\nVOICE_TTS=piper\n"
    assert "nechávám" in capsys.readouterr().out
    # bez přepínače se do .env nesahá
    env.write_text("DJANGO_DEBUG=True\n", encoding="utf-8")
    call_command("pripravit_hlas", "--jen-zkouska")
    assert env.read_text(encoding="utf-8") == "DJANGO_DEBUG=True\n"


def test_pripravit_hlas_bez_knihoven_rekne_jak_je_nainstalovat(settings, tmp_path, monkeypatch):
    settings.VOICE_DIR = str(tmp_path / "hlas")
    monkeypatch.setattr(voice, "_installed", lambda module: False)
    with pytest.raises(CommandError, match="requirements/hlas.txt"):
        call_command("pripravit_hlas")
    assert not (tmp_path / "hlas").exists()


def test_zkouska_okruhu_pozna_ze_prepis_plete(settings, tmp_path, monkeypatch, capsys):
    """Zkouška: hlas řekne větu → přepis → výklad. Když přepis plete, příkaz to řekne."""
    settings.VOICE_DIR = str(tmp_path / "hlas")
    monkeypatch.setattr(voice, "_installed", lambda module: True)
    spoken = _Voice()
    monkeypatch.setattr(voice, "_piper", lambda: spoken)
    voice._spoken.clear()
    heard = iter(["Asistentko, další.", "Zpět.", "Asistentko, co teď?",
                  "Asistentko, jak založím účet kolegovi?", "Dneska je venku hezky."])
    monkeypatch.setattr(voice, "transcribe", lambda samples: next(heard))
    call_command("pripravit_hlas", "--jen-zkouska")
    out = capsys.readouterr().out
    assert "Hlas je připravený." in out and out.count("✓") == 5 and "✗" not in out
    assert len(spoken.read) == 5
    voice._spoken.clear()
    monkeypatch.setattr(voice, "transcribe", lambda samples: "Titulky vytvořil někdo jiný.")
    call_command("pripravit_hlas", "--jen-zkouska")
    out = capsys.readouterr().out
    assert "Správně vyloženo 1 z 5" in out and "WHISPER_MODEL=medium" in out
    voice._spoken.clear()


def test_pripravit_hlas_rekne_cesky_kdyz_knihovna_nejde_nacist(settings, tmp_path, monkeypatch):
    """Knihovna je nainstalovaná, ale nenačte se (na Windows chybějící DLL) – žádný výpis chyby programu."""
    import builtins

    settings.VOICE_DIR = str(tmp_path / "hlas")
    monkeypatch.setattr(voice, "_installed", lambda module: True)
    real_import = builtins.__import__

    def broken(name, *args, **kwargs):
        if name.split(".")[0] in ("faster_whisper", "piper_tts"):
            raise ImportError("DLL load failed while importing _ext")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken)
    with pytest.raises(CommandError, match="Visual C\\+\\+ Redistributable") as caught:
        call_command("pripravit_hlas", "--bez-zkousky")
    assert "faster-whisper" in str(caught.value) and "DLL load failed" in str(caught.value)
    # model řeči už je, chybí jen hlas: hláška mluví o čtení nahlas
    (tmp_path / "hlas" / "whisper" / settings.WHISPER_MODEL).mkdir(parents=True)
    (tmp_path / "hlas" / "whisper" / settings.WHISPER_MODEL / "model.bin").write_bytes(b"x")
    with pytest.raises(CommandError, match="piper-tts"):
        call_command("pripravit_hlas", "--bez-zkousky")
    monkeypatch.setattr(builtins, "__import__", real_import)
    # zkouška: hlas se nepodaří spustit (poškozený model…)
    monkeypatch.setattr(voice, "synthesize", lambda text: (_ for _ in ()).throw(RuntimeError("model je poškozený")))
    with pytest.raises(CommandError, match="Zkouška se nepovedla") as caught:
        call_command("pripravit_hlas", "--jen-zkouska")
    assert "model je poškozený" in str(caught.value)


# --- skutečné modely (jen když na počítači jsou) ---------------------------------------

@pytest.mark.skipif(bool(voice.whisper_missing() or voice.piper_missing()),
                    reason="modely řeči nejsou stažené (python manage.py pripravit_hlas)")
def test_skutecny_okruh_hlas_prepis_vyklad():
    import numpy as np

    voice._spoken.clear()
    audio = voice.synthesize("Asistentko, další.")
    with wave.open(io.BytesIO(audio), "rb") as wav:
        samples = voice.to_rate(
            np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768.0,
            wav.getframerate())
    result = voice.interpret(voice.transcribe(samples), tour=True, labels=CARD)
    assert result["kind"] == "button" and result["label"] == "Další"
