"""
Připraví hlas asistentky na tomto počítači.

Stáhne, co chybí – model řeči (Whisper) a hlas pro čtení (Piper) – do složky ``VOICE_DIR``
(výchozí ``hlas/`` vedle aplikace, není v gitu) a vyzkouší celý okruh: hlas řekne několik
vět, přepis je přepíše a asistentka je vyloží. Zkouška ukáže i to, jak rychlý je přepis na
tomhle počítači.

    python manage.py pripravit_hlas              stáhnout, co chybí, a vyzkoušet
    python manage.py pripravit_hlas --zapnout    navíc zapnout hlas v .env
    python manage.py pripravit_hlas --jen-zkouska

Knihovny instaluje ``zapnout-hlas.bat`` (``python -m pip install -r requirements/hlas.txt``).
Řeč se přepisuje v tomto počítači; internet je potřeba jen jednou, na stažení modelů.
"""

import io
import re
import time
import wave
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.assistant import voice
from apps.core import envfile

CARD = ["Zpět", "Další", "Ukončit průvodce"]
# co hlas řekne → v jaké situaci → jaký výklad má vyjít
TRIAL = (
    ("Asistentko, další.", {"tour": True, "labels": CARD}, "button"),
    ("Zpět.", {"tour": True, "labels": CARD}, "button"),
    ("Asistentko, co teď?", {}, "tab"),
    ("Asistentko, jak založím účet kolegovi?", {}, "question"),
    ("Dneska je venku hezky.", {"tour": True, "labels": CARD}, "none"),
)
INSTALL = "python -m pip install -r requirements/hlas.txt"
# knihovna je nainstalovaná, ale nejde načíst – na Windows typicky chybí běhové knihovny C++
LOAD_FAILED = ("Knihovnu pro {} se nepodařilo načíst ({}). Na Windows k ní bývá potřeba "
               "„Microsoft Visual C++ Redistributable“ (x64) – nainstalujte ji a příkaz spusťte znovu.")


class Command(BaseCommand):
    help = "Stáhne modely řeči pro hlas asistentky, vyzkouší je a případně hlas zapne v .env."

    def add_arguments(self, parser):
        parser.add_argument("--zapnout", action="store_true",
                            help="zapsat do .env VOICE_STT=local a VOICE_TTS=piper")
        parser.add_argument("--jen-zkouska", action="store_true", help="nic nestahovat")
        parser.add_argument("--bez-zkousky", action="store_true", help="jen stáhnout")

    def handle(self, *args, **options):
        self._libraries()
        if not options["jen_zkouska"]:
            self._whisper()
            self._piper()
        if options["zapnout"]:
            self._enable(envfile.path())
        if not options["bez_zkousky"]:
            self._trial()

    # --- knihovny a modely -------------------------------------------------------------

    def _libraries(self):
        missing = [name for module, name in (("faster_whisper", "faster-whisper"),
                                             ("piper_tts", "piper-tts"))
                   if not voice._installed(module)]
        if missing:
            raise CommandError(f"Chybí knihovny: {', '.join(missing)}. Nainstalujte je: {INSTALL}")

    def _whisper(self):
        target = voice.whisper_path()
        if (target / "model.bin").exists():
            self.stdout.write(f"Model řeči „{settings.WHISPER_MODEL}“ už je stažený.")
            return
        try:
            from faster_whisper import download_model
        except Exception as exc:               # noqa: BLE001 – ImportError, chybějící DLL…
            raise CommandError(LOAD_FAILED.format("přepis řeči (faster-whisper)", exc)) from exc

        self.stdout.write(f"Stahuji model řeči „{settings.WHISPER_MODEL}“ (stovky MB)…")
        target.mkdir(parents=True, exist_ok=True)
        try:
            download_model(settings.WHISPER_MODEL, output_dir=str(target))
        except Exception as exc:               # noqa: BLE001 – síť, místo na disku, název modelu
            raise CommandError(f"Model řeči se nepodařilo stáhnout: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Model řeči je ve složce {target}."))

    def _piper(self):
        target = voice.piper_path()
        if target.exists() and Path(f"{target}.json").exists():
            self.stdout.write(f"Hlas „{settings.PIPER_VOICE}“ už je stažený.")
            return
        try:
            from piper_tts.download_voices import download_voice
        except Exception as exc:               # noqa: BLE001
            raise CommandError(LOAD_FAILED.format("čtení nahlas (piper-tts)", exc)) from exc

        self.stdout.write(f"Stahuji hlas „{settings.PIPER_VOICE}“ (desítky MB)…")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            download_voice(settings.PIPER_VOICE, target.parent)
        except Exception as exc:               # noqa: BLE001
            raise CommandError(f"Hlas se nepodařilo stáhnout: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Hlas je ve složce {target.parent}."))

    # --- zapnutí v .env ----------------------------------------------------------------

    def _enable(self, env_file: Path):
        if not env_file.exists():
            self.stdout.write("Soubor .env neexistuje – hlas zapněte ručně (VOICE_STT=local, "
                              "VOICE_TTS=piper).")
            return
        text = env_file.read_text(encoding="utf-8")
        changed = []
        for name, value in (("VOICE_STT", "local"), ("VOICE_TTS", "piper")):
            match = re.search(rf"^{name}=(.*)$", text, flags=re.MULTILINE)
            current = match.group(1).strip().strip("\"'").lower() if match else ""
            if current not in ("", "off"):
                self.stdout.write(f"{name} je v .env nastavené na „{current}“ – nechávám.")
                continue
            line = f"{name}={value}"
            if match:
                text = text[:match.start()] + line + text[match.end():]
            else:
                if not changed and "# Hlas asistentky" not in text:
                    text = text.rstrip("\n") + (
                        "\n\n# Hlas asistentky: řeč se přepisuje v tomto počítači (local),\n"
                        "# nahlas čte místní hlas (piper). Vypnutí: off.\n")
                else:
                    text = text.rstrip("\n") + "\n"
                text += line + "\n"
            changed.append(line)
        if changed:
            env_file.write_text(text, encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(
                "Do .env zapsáno: " + ", ".join(changed) + ". Platí po novém spuštění aplikace."))

    # --- zkouška -----------------------------------------------------------------------

    def _trial(self):
        """Hlas řekne větu → přepis ji přepíše → výklad. Bez mikrofonu a reproduktorů."""
        import numpy as np

        self.stdout.write("Zkouška: hlas říká věty a přepis je čte…")
        good, spoken, spent = 0, 0.0, 0.0
        for sentence, situation, expected in TRIAL:
            try:
                audio = voice.synthesize(sentence)
                with wave.open(io.BytesIO(audio), "rb") as wav:
                    rate = wav.getframerate()
                    frames = wav.readframes(wav.getnframes())
                samples = voice.to_rate(
                    np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0, rate)
                started = time.monotonic()
                heard = voice.transcribe(samples)
                took = time.monotonic() - started
            except voice.NotReady as exc:
                raise CommandError(str(exc)) from exc
            except Exception as exc:           # noqa: BLE001 – knihovna nejde načíst, poškozený model…
                raise CommandError(
                    f"Zkouška se nepovedla – hlas nebo přepis se nepodařilo spustit "
                    f"({type(exc).__name__}: {exc}). Zkuste smazat složku {voice.voice_dir()} a příkaz "
                    "spustit znovu; na Windows může chybět „Microsoft Visual C++ Redistributable“ (x64)."
                ) from exc
            result = voice.interpret(heard, **situation)
            ok = result["kind"] == expected
            good += ok
            spoken += len(samples) / voice.RATE
            spent += took
            self.stdout.write(f"  {'✓' if ok else '✗'} řečeno: {sentence}  |  slyšeno: {heard or '—'}"
                              f"  |  výklad: {result['kind']}  ({took:.1f} s)")
        self.stdout.write(f"Přepis {spoken:.0f} s řeči trval {spent:.0f} s "
                          f"(průměrně {spent / len(TRIAL):.1f} s na větu).")
        if good == len(TRIAL):
            self.stdout.write(self.style.SUCCESS("Hlas je připravený."))
        else:
            self.stdout.write(self.style.WARNING(
                f"Správně vyloženo {good} z {len(TRIAL)} vět. Hlas půjde zapnout, ale přepis se "
                "plete – zkuste větší model (WHISPER_MODEL=medium v .env) a příkaz spusťte znovu."))
