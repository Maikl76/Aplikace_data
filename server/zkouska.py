"""
Zkouška dvou vchodů na vlastním počítači (vyzkouset-vchody.bat, docs/server.md).

Pustí vedle sebe dvě kopie aplikace nad stejnou místní databází:

    http://localhost:8000   vnitřní vchod – celá aplikace, jako v laboratoři
    http://localhost:8001   vnější vchod – jen nastavení, přihlášení heslem a kódem z telefonu

Postup zkoušky: 1) ve vnitřním vchodu se přihlaste a v Můj účet → Kód z telefonu si kód
nastavte, 2) ve vnějším vchodu se přihlaste heslem a kódem – uvidíte jen nastavení a adresy
se sportovci odmítne. Nic se neinstaluje ani nemění; po zavření okna je vše jako dřív.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INNER, OUTER = 8000, 8001


def commands(host: str, inner: int = INNER, outer: int = OUTER) -> list[tuple[str, list[str], dict]]:
    """Dva vývojové servery: vnitřní ví o adrese vnějšího, vnější běží jako vnější vchod."""
    manage = [sys.executable, str(ROOT / "manage.py"), "runserver", "--noreload"]
    shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
    common = dict(os.environ, DJANGO_DEBUG="False", PYTHONUNBUFFERED="1")
    if host == "0.0.0.0":      # i z telefonu na domácí Wi‑Fi
        common["DJANGO_ALLOWED_HOSTS"] = "*"
    return [
        ("vnitřní vchod", [*manage, f"{host}:{inner}"],
         dict(common, OUTER_ENTRANCE="False", OUTER_URL=f"http://{shown}:{outer}")),
        ("vnější vchod", [*manage, f"{host}:{outer}"],
         dict(common, OUTER_ENTRANCE="True")),
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Zkouška vnitřního a vnějšího vchodu vedle sebe.")
    parser.add_argument("--sit", action="store_true",
                        help="pustit i pro telefon a tablet ve stejné síti (domácí Wi‑Fi)")
    parser.add_argument("--bez-prohlizece", action="store_true")
    args = parser.parse_args(argv)
    host = "0.0.0.0" if args.sit else "127.0.0.1"
    running = []
    try:
        for label, command, env in commands(host):
            running.append((label, subprocess.Popen(command, cwd=ROOT, env=env)))
        time.sleep(4)
        print("\n" + "=" * 72)
        print(f"  Vnitřní vchod (celá aplikace):      http://localhost:{INNER}")
        print(f"  Vnější vchod (jen nastavení, kód):  http://localhost:{OUTER}")
        print("  1) Ve vnitřním vchodu: Můj účet → Kód z telefonu → nastavit.")
        print("  2) Ve vnějším vchodu: přihlásit se heslem a kódem z telefonu.")
        if args.sit:
            print("  Z telefonu ve stejné síti: http://ADRESA-POCITACE:8001 (adresa = řádek IPv4).")
        print("  Ukončení: Ctrl+C nebo zavřete okno.")
        print("=" * 72 + "\n", flush=True)
        if not args.bez_prohlizece:
            webbrowser.open(f"http://localhost:{INNER}/ucet/")
            webbrowser.open(f"http://localhost:{OUTER}/")
        while all(process.poll() is None for _, process in running):
            time.sleep(1)
        for label, process in running:
            if process.poll() is not None:
                print(f"{label} skončil (kód {process.returncode}).")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for _, process in running:
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
