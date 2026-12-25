"""
Asistentka – hlas: řeč na text, výklad toho, co bylo řečeno, a čtení nahlas.

Rozhodnuto 12/2026:

* **V laboratoři se řeč přepisuje v tomto počítači** (Whisper, ``VOICE_STT=local``):
  nahrávka nikam neodchází a neukládá se. Ve zkušebním provozu smí rozpoznávat prohlížeč
  (``browser``) – nahrávka pak jde na servery jeho výrobce, proto jen se smyšlenými daty
  a s upozorněním.
* **Poslech je stálý, bez tlačítka.** Asistentka proto reaguje jen na **oslovení**
  („Asistentko, …“); když běží průvodce, navíc na samostatně vyslovený povel („další“,
  „zpět“, „přeskočit“, „ukončit“). Co oslovením ani povelem není, se zahodí: prohlížeči se
  nevrací, neukládá se a neloguje (``interpret`` vrátí jen ``{"kind": "none"}``).
* Hlasem jde **ovládat průvodce a nadiktovat otázku**. Asistentka dál nic nemění: povel
  jen zmáčkne tlačítko na kartě průvodce, které tam uživatel má.
* **Nahlas čte místní hlas** (Piper, ``VOICE_TTS=piper``).

Modely řeči nejsou v repozitáři; do ``VOICE_DIR`` je stáhne ``manage.py pripravit_hlas``.
Knihovny (faster-whisper, piper-tts) se importují až při použití – bez hlasu nejsou potřeba.
"""

from __future__ import annotations

import io
import os
import re
import threading
import unicodedata
import wave
from collections import OrderedDict
from pathlib import Path

from django.conf import settings

STT_MODES = ("off", "local", "browser")
TTS_MODES = ("off", "piper", "browser")

RATE = 16000                # prohlížeč posílá 16 kHz, mono, 16 bitů
MAX_SECONDS = 20            # delší úsek řeči se nepřijme (povel ani otázka tak dlouhé nejsou)
MIN_SECONDS = 0.25
MAX_BYTES = RATE * 2 * MAX_SECONDS + 4096
FORM_OVERHEAD = 16 * 1024   # ostatní pole formuláře (popisky tlačítek, příznaky) a jeho obálka
MAX_TEXT = 400              # rozpoznaný text z prohlížeče (režim browser)
MAX_SPEAK = 600             # nejdelší text, který se přečte najednou
MAX_LABELS = 12

# Slovník pro Whisper: jen odborná slova, která by jinak pletl. Oslovení ani povely v něm
# být nesmějí – co má model ve slovníku, umí si v šumu „domyslet“, a z hluku by tak vzniklo
# falešné oslovení nebo povel (hlídá to test).
WHISPER_PROMPT = ("Průvodce, testovací den, baterie testů, sportovec, zpráva, pravidlo, "
                  "genová karta, import z přístroje, CMJ, IMTP, MDC, SWC, RPE.")


class NotReady(Exception):
    """Hlas je zapnutý, ale chybí knihovna nebo model (říká co a jak to napravit)."""


class BadAudio(ValueError):
    """Nahrávka není to, co prohlížeč posílá (WAV 16 kHz mono 16 bitů, rozumně dlouhý)."""


# --- režimy ----------------------------------------------------------------------------

def stt_mode() -> str:
    mode = getattr(settings, "VOICE_STT", "off")
    return mode if mode in STT_MODES else "off"


def tts_mode() -> str:
    mode = getattr(settings, "VOICE_TTS", "off")
    return mode if mode in TTS_MODES else "off"


def enabled() -> bool:
    return stt_mode() != "off"


def voice_dir() -> Path:
    return Path(getattr(settings, "VOICE_DIR", "") or Path(settings.BASE_DIR) / "hlas")


def whisper_path() -> Path:
    return voice_dir() / "whisper" / settings.WHISPER_MODEL


def piper_path() -> Path:
    return voice_dir() / "piper" / f"{settings.PIPER_VOICE}.onnx"


def _installed(module: str) -> bool:
    from importlib.util import find_spec

    try:
        return find_spec(module) is not None
    except (ImportError, ValueError):
        return False


FIX = "Spusťte zapnout-hlas.bat (nebo „python manage.py pripravit_hlas“)."


def whisper_missing() -> str:
    """Co chybí místnímu přepisu (prázdné = nic)."""
    if not _installed("faster_whisper"):
        return "Chybí knihovna pro přepis řeči (faster-whisper). " + FIX
    if not (whisper_path() / "model.bin").exists():
        return f"Chybí model řeči „{settings.WHISPER_MODEL}“. " + FIX
    return ""


def piper_missing() -> str:
    """Co chybí místnímu hlasu (prázdné = nic)."""
    if not (_installed("piper_tts") or _installed("piper")):
        return "Chybí knihovna pro čtení nahlas (piper-tts). " + FIX
    if not piper_path().exists() or not Path(f"{piper_path()}.json").exists():
        return f"Chybí hlas „{settings.PIPER_VOICE}“. " + FIX
    return ""


def stt_problem() -> str:
    """Proč zapnutý místní přepis nejde (prázdné = připraveno, nebo se nepoužívá)."""
    return whisper_missing() if stt_mode() == "local" else ""


def tts_problem() -> str:
    """Proč zapnutý místní hlas nejde (prázdné = připraveno, nebo se nepoužívá)."""
    return piper_missing() if tts_mode() == "piper" else ""


# --- výklad: co bylo řečeno -----------------------------------------------------------

WORD = re.compile(r"[^\W_]+", re.UNICODE)
# Oslovení: „asistentko“ (i s běžnými přeslechy přepisu) mezi prvními slovy věty. Jiný tvar
# („asistentka“, jak ho přepis občas napíše) platí jen jako první slovo – „naše asistentka
# má dovolenou“ oslovení není a nesmí z něj vzniknout otázka.
WAKE = ("asisten", "assisten", "asistan", "assistan")
WAKE_WITHIN = 3             # „hej asistentko“, „prosím tě asistentko“
FILLERS = {"prosim", "te", "tak", "no", "a", "uz", "ok", "okej", "dobre", "hele", "hej",
           "tedy", "teda", "jo"}

NEXT = {"dalsi", "dal", "dalsi krok", "pokracuj", "pokracovat", "pokracujeme", "jdeme dal",
        "muzeme dal", "hotovo", "mam hotovo", "je hotovo"}
BACK = {"zpet", "zpatky", "krok zpet", "o krok zpet", "predchozi", "predchozi krok", "vrat se"}
SKIP = {"preskoc", "preskocit", "preskoc to", "preskocit krok", "preskoc krok"}
END = {"ukoncit", "ukonci", "konec", "ukoncit pruvodce", "ukonci pruvodce", "konec pruvodce",
       "skonci"}
REPEAT = {"zopakuj", "zopakuj to", "znovu", "opakuj", "jeste jednou", "precti to znovu",
          "rekni to znovu"}
ACTIONS = (("next", NEXT), ("back", BACK), ("skip", SKIP), ("end", END), ("repeat", REPEAT))
# Bez oslovení (jen když běží průvodce) platí užší sada: slova, která v laboratoři běžně
# zaznívají i jinak („hotovo“, „konec“, „znovu“), by průvodce posouvala omylem.
BARE = {"dalsi": "next", "dalsi krok": "next", "pokracuj": "next", "pokracovat": "next",
        "zpet": "back", "zpatky": "back", "krok zpet": "back",
        "preskoc": "skip", "preskocit": "skip",
        "ukoncit": "end", "ukonci": "end", "ukoncit pruvodce": "end", "ukonci pruvodce": "end",
        "konec pruvodce": "end",
        "zopakuj": "repeat", "zopakuj to": "repeat"}
# povel → tlačítko karty průvodce (první, které na kartě je)
BUTTONS = {
    "next": ("Další", "Hotovo", "Pokračovat v průvodci"),
    "back": ("Zpět",),
    "skip": ("Přeskočit", "Další", "Hotovo"),
    "end": ("Ukončit průvodce",),
}
CONFIRM = {"ano", "odeslat", "odesli", "posli", "posli to", "muzes"}
CANCEL = {"zrusit", "zrus", "zrus to", "ne", "storno", "neposilej", "neposilat", "stop"}

# obecné povely – jen s oslovením
GENERAL = (
    ({"co ted", "co mam delat", "co mam udelat", "co dal", "co me ceka"}, {"kind": "tab", "tab": "ted"}),
    ({"otevri", "otevri se", "ukaz se", "otevri panel"}, {"kind": "panel", "open": True}),
    ({"zavri", "zavri se", "schovej se", "zavri panel"}, {"kind": "panel", "open": False}),
    ({"prestan poslouchat", "neposlouchej", "vypni hlas", "vypni mikrofon", "vypni se",
      "vypnout hlas"}, {"kind": "voice", "on": False}),
    ({"ticho", "nemluv", "prestan cist", "necti", "necti nahlas", "bud zticha"},
     {"kind": "reading", "on": False}),
    ({"cti nahlas", "cti", "mluv", "predcitej", "cti mi to"}, {"kind": "reading", "on": True}),
    ({"dekuji", "dekuju", "diky", "dik"}, {"kind": "say", "text": "Není zač."}),
)
TOUR_START = ("proved me", "proved nas", "provedes me", "spust pruvodce", "pust pruvodce",
              "chci pruvodce", "ukaz mi pruvodce", "pruvodce", "pruvodcem")
RUN = {"spust", "pust", "zacni", "otevri", "ukaz"}      # „spusť import“ – jen když průvodce sedí
# podle čeho se pozná, kterého průvodce uživatel chce (začátky slov, bez diakritiky)
TOUR_WORDS = {
    "pracoviste": ("pracovist", "nastaven"),
    "den": ("testovac", "dnem", "den", "zprav", "mereni"),
    "pravidlo": ("pravidl",),
    "klient": ("klient", "vzor", "genetik"),
    "gen": ("gen", "kart"),
    "import": ("import", "pristroj", "export"),
}

NO_TOUR = "Teď žádný průvodce neběží. Řekněte třeba „Asistentko, proveď mě testovacím dnem“."
ON_YOU = ("Tenhle krok je na vás – klikněte na místo, kam ukazuje šipka. "
          "Nechcete-li ho dělat, řekněte „přeskočit“.")
NOT_UNDERSTOOD = "Nerozuměla jsem. Řekněte třeba „Asistentko, co teď?“ nebo rovnou otázku."
NONE = {"kind": "none"}


def plain(text: str) -> str:
    """Bez diakritiky, malými písmeny, jen slova oddělená mezerou."""
    text = unicodedata.normalize("NFD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn").lower()
    return " ".join(WORD.findall(text))


def _wake(tokens: list[str]) -> int:
    """Kolikáté slovo věty je oslovení (−1 = věta asistentku neoslovuje)."""
    for index, token in enumerate(tokens[:WAKE_WITHIN]):
        if token.startswith(WAKE) and (index == 0 or token.endswith("ko")):
            return index
    return -1


def _trim(tokens: list[str]) -> list[str]:
    """Bez vycpávek na krajích („tak další prosím“ → „další“)."""
    start, end = 0, len(tokens)
    while start < end and tokens[start] in FILLERS:
        start += 1
    while end > start and tokens[end - 1] in FILLERS:
        end -= 1
    return tokens[start:end]


def _action(phrase: str) -> str:
    for name, phrases in ACTIONS:
        if phrase in phrases:
            return name
    return ""


def _labels(raw) -> list[str]:
    """Popisky tlačítek karty průvodce, jak je poslal prohlížeč – jen krátké texty."""
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            raw = []
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(item).strip()[:60] for item in raw[:MAX_LABELS] if str(item).strip()]


def _press(action: str, labels: list[str]) -> dict:
    """Povel průvodce → tlačítko, které na kartě je; jinak věta, proč to nejde."""
    if action == "repeat":
        return {"kind": "repeat"}
    for label in BUTTONS[action]:
        if label in labels:
            return {"kind": "button", "label": label}
    if action == "next" and "Přeskočit" in labels:
        return {"kind": "say", "text": ON_YOU}
    return {"kind": "say", "text": {"next": "Tady není kam pokračovat.",
                                    "back": "Tady už není kam zpět.",
                                    "skip": "Tenhle krok přeskočit nejde.",
                                    "end": NO_TOUR}[action]}


def _named_button(tokens: list[str], labels: list[str]) -> str:
    """
    Tlačítko řečené jeho popiskem („sportovec ještě není v aplikaci“): všechna řečená slova
    jsou v popisku a pokrývají ho aspoň ze 60 %.
    """
    said = set(tokens)
    if len(said) < 2:
        return ""
    for label in labels:
        words = set(plain(label).split())
        if words and said <= words and len(said) / len(words) >= 0.6:
            return label
    return ""


def _tour(tokens: list[str], user) -> dict:
    """„Proveď mě …“ → průvodce, na kterého má účet oprávnění; jinak nabídka průvodců."""
    from . import tours

    allowed = [t["key"] for t in tours.for_user(user)] if user is not None else []
    best, hits = "", 0
    for key in allowed:
        count = sum(1 for token in tokens
                    if any(token.startswith(stem) for stem in TOUR_WORDS.get(key, ())))
        if count > hits:
            best, hits = key, count
    return {"kind": "tour", "key": best} if best else {"kind": "tab", "tab": "pruvodci"}


def interpret(text: str, *, user=None, tour: bool = False, labels=(), addressed: bool = False,
              pending: bool = False) -> dict:
    """
    Co s tím, co bylo řečeno.

    ``tour`` – na stránce je karta průvodce (``labels`` = popisky jejích tlačítek);
    ``addressed`` – předchozí věta byla jen oslovení, tahle k němu patří;
    ``pending`` – nadiktovaná otázka čeká na odeslání („ano“ / „zrušit“).

    Vrací slovník s ``kind``: ``none`` (neosloveno – nic dalšího se nevrací), ``button``,
    ``repeat``, ``say``, ``tab``, ``panel``, ``tour``, ``voice``, ``reading``, ``listen``
    (jen oslovení), ``question``, ``confirm``, ``cancel``. U všeho kromě ``none`` je
    ``heard`` – co asistentka slyšela.
    """
    text = " ".join((text or "").split())[:MAX_TEXT]
    words = list(WORD.finditer(text))
    tokens = [plain(match.group()) for match in words]
    if not tokens:
        return dict(NONE)
    labels = _labels(labels)

    def heard(result: dict) -> dict:
        return {**result, "heard": text[:200]}

    whole = " ".join(_trim(tokens))
    if pending and whole in CONFIRM:
        return heard({"kind": "confirm"})
    if pending and whole in CANCEL:
        return heard({"kind": "cancel"})

    wake = _wake(tokens)
    if wake < 0 and not addressed:
        # Bez oslovení: jen povel průvodce, a jen když je to celá věta.
        if tour:
            if whole in BARE:
                return heard(_press(BARE[whole], labels))
            label = _named_button(_trim(tokens), labels)
            if label:
                return heard({"kind": "button", "label": label})
        return dict(NONE)

    rest = tokens[wake + 1:]
    original = text[words[wake + 1].start():].strip() if len(words) > wake + 1 else ""
    if wake > 0 and not _trim(rest):
        # oslovení až za povelem: „Co teď, asistentko?“, „Další, asistentko.“
        rest = tokens[:wake]
        original = text[:words[wake].start()].strip()
    said = _trim(rest)
    phrase = " ".join(said)
    if not said:
        return heard({"kind": "listen"})
    if pending and phrase in CONFIRM:           # „Asistentko, zrušit“ platí stejně jako „zrušit“
        return heard({"kind": "confirm"})
    if pending and phrase in CANCEL:
        return heard({"kind": "cancel"})

    action = _action(phrase)
    if action:
        return heard(_press(action, labels) if tour else {"kind": "say", "text": NO_TOUR})
    for phrases, result in GENERAL:
        if phrase in phrases:
            return heard(dict(result))
    if tour:
        label = _named_button(said, labels)
        if label:
            return heard({"kind": "button", "label": label})
    for start in TOUR_START:
        if phrase == start or phrase.startswith(start + " "):
            return heard(_tour(said[len(start.split()):], user))
    if said[0] in RUN and len(said) > 1:
        chosen = _tour(said[1:], user)
        if chosen["kind"] == "tour":
            return heard(chosen)
    if len(said) < 2:
        return heard({"kind": "say", "text": NOT_UNDERSTOOD})

    from .answer import MAX_QUESTION

    question = original.strip(" ,;:–-").lstrip(".!?")
    question = (question[:1].upper() + question[1:])[:MAX_QUESTION]
    return heard({"kind": "question", "text": question})


# --- řeč na text (Whisper v tomto počítači) --------------------------------------------

_lock = threading.Lock()           # modely se načítají jednou
_work = threading.Lock()           # přepisuje se po jednom (ať hlas nezabere celý počítač)
_models: dict = {}
_loading: dict = {}
_failed: dict = {}                 # model, který se nepodařilo načíst → proč


def read_wav(data: bytes):
    """WAV z prohlížeče → vzorky (float32, 16 kHz). Jiný formát ani délku nepřijme."""
    import numpy as np

    if not data or len(data) > MAX_BYTES:
        raise BadAudio("Nahrávka chybí nebo je moc dlouhá.")
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
                raise BadAudio("Čekám zvuk 16 kHz, mono, 16 bitů.")
            frames = wav.readframes(wav.getnframes())
    except BadAudio:
        raise
    except Exception as exc:        # noqa: BLE001 – na poškozený soubor odpovídá knihovna různě
        # (wave.Error, EOFError, RuntimeError, struct.error…); nic z toho nesmí shodit požadavek
        raise BadAudio("Tohle není zvuk WAV.") from exc
    frames = frames[:len(frames) - len(frames) % 2]         # useknutý poslední vzorek
    seconds = len(frames) / 2 / RATE
    if seconds < MIN_SECONDS:
        raise BadAudio("Nahrávka je moc krátká.")
    if seconds > MAX_SECONDS:
        raise BadAudio("Nahrávka je moc dlouhá.")
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def to_rate(samples, rate: int):
    """Vzorky v jiné vzorkovací frekvenci → 16 kHz (lineárně; pro řeč to stačí)."""
    import numpy as np

    if rate == RATE or not len(samples):
        return samples
    count = max(1, int(len(samples) * RATE / rate))
    return np.interp(np.linspace(0, len(samples) - 1, count), np.arange(len(samples)),
                     samples).astype(np.float32)


def _threads() -> int:
    wanted = int(getattr(settings, "WHISPER_THREADS", 0) or 0)
    return wanted if wanted > 0 else max(1, min(4, (os.cpu_count() or 2) // 2))


def _whisper():
    problem = whisper_missing()
    if problem:
        raise NotReady(problem)
    with _lock:
        if "whisper" not in _models:
            from faster_whisper import WhisperModel

            _models["whisper"] = WhisperModel(str(whisper_path()), device="cpu",
                                              compute_type="int8", cpu_threads=_threads(),
                                              local_files_only=True)
        return _models["whisper"]


def transcribe(samples) -> str:
    """Úsek řeči → text. Běží v tomto počítači; nahrávka se nikam neukládá."""
    model = _whisper()
    with _work:
        segments, _info = model.transcribe(
            samples, language="cs", task="transcribe", beam_size=5, temperature=0.0,
            condition_on_previous_text=False, without_timestamps=True,
            initial_prompt=WHISPER_PROMPT, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400})
        # úsek, který model sám považuje za ticho nebo šum, se nebere
        parts = [segment.text.strip() for segment in segments
                 if not (segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0)]
    return " ".join(part for part in parts if part)


# --- čtení nahlas (Piper v tomto počítači) ---------------------------------------------

_spoken: OrderedDict = OrderedDict()        # posledních pár přečtených textů (kroky se opakují)
KEEP_SPOKEN = 48


def speakable(text: str) -> str:
    """Text k přečtení: bez značek, se znaky, které hlas umí; nejvýš MAX_SPEAK znaků."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    for old, new in (("→", ", "), ("·", ", "), ("›", ", "), ("„", ""), ("“", ""), ("”", ""),
                     ("…", "."), ("–", ", "), ("✓", ""), ("&nbsp;", " ")):
        text = text.replace(old, new)
    text = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(text.split()))
    text = re.sub(r",(\s*,)+", ",", text).strip(" ,")
    if len(text) > MAX_SPEAK:
        cut = text[:MAX_SPEAK]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = (cut[:end + 1] if end > MAX_SPEAK // 2 else cut.rsplit(" ", 1)[0] + ".")
        text += " Zbytek je na obrazovce."
    return text


def _piper():
    problem = piper_missing()
    if problem:
        raise NotReady(problem)
    with _lock:
        if "piper" not in _models:
            try:
                from piper_tts import PiperVoice
            except ImportError:                 # starší název balíčku
                from piper import PiperVoice

            _models["piper"] = PiperVoice.load(str(piper_path()))
        return _models["piper"]


def synthesize(text: str) -> bytes:
    """Text → zvuk WAV místním hlasem."""
    text = speakable(text)
    if not text:
        return b""
    if text in _spoken:
        _spoken.move_to_end(text)
        return _spoken[text]
    voice = _piper()
    buffer = io.BytesIO()
    with _work, wave.open(buffer, "wb") as wav:
        voice.synthesize_wav(text, wav)
    audio = buffer.getvalue()
    _spoken[text] = audio
    while len(_spoken) > KEEP_SPOKEN:
        _spoken.popitem(last=False)
    return audio


# --- připravenost ----------------------------------------------------------------------

def _load(name: str, loader) -> None:
    try:
        loader()
        _failed.pop(name, None)
    except Exception as exc:               # noqa: BLE001 – důvod se ukáže uživateli, vlákno nesmí spadnout
        _failed[name] = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        _loading.pop(name, None)


def warm_up() -> dict:
    """
    Stav hlasu pro prohlížeč. Modely se načítají na pozadí při prvním zapnutí hlasu –
    první věta by jinak čekala několik sekund.
    """
    problems = [p for p in (stt_problem(), tts_problem()) if p]
    waiting = False
    if not problems:
        for name, wanted, loader, label in (
                ("whisper", stt_mode() == "local", _whisper, "Model řeči"),
                ("piper", tts_mode() == "piper", _piper, "Hlas pro čtení")):
            if not wanted or name in _models:
                continue
            if name in _failed:            # načtení už jednou selhalo – neopakovat dokola
                problems.append(f"{label} se nepodařilo načíst ({_failed[name]}). " + FIX)
                continue
            waiting = True
            if name not in _loading:
                thread = threading.Thread(target=_load, args=(name, loader), daemon=True)
                _loading[name] = thread
                thread.start()
    return {"prepis": stt_mode(), "cteni": tts_mode(), "pripraveno": not problems and not waiting,
            "nacitam": waiting, "problem": " ".join(problems)}
