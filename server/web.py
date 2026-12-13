"""
Provozní webový server jednoho vchodu. Spouští ho hlídač (server/sprava.py), ručně:

    python server/web.py --vchod vnitrni --adresa 0.0.0.0:8000
    python server/web.py --vchod vnejsi --adresa 0.0.0.0:8443 --cert cert.pem --klic key.pem

Vnitřní vchod je celá aplikace pro počítače v laboratoři. Vnější vchod (apps/core/entrance.py)
obslouží jen přihlášení a nastavení a k datům sportovců se nedostane. Webový server je
cheroot: čistý Python, běží i na Windows a umí šifrované spojení bez dalšího programu.
"""

import argparse
import os
import signal
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse(argv=None):
    parser = argparse.ArgumentParser(description="Webový server jednoho vchodu aplikace.")
    parser.add_argument("--vchod", choices=("vnitrni", "vnejsi"), required=True)
    parser.add_argument("--adresa", default="127.0.0.1:8000", help="kde poslouchat (adresa:port)")
    parser.add_argument("--cert", default="", help="certifikát pro šifrované spojení (PEM)")
    parser.add_argument("--klic", default="", help="soukromý klíč k certifikátu (PEM)")
    parser.add_argument("--vlakna", type=int, default=16, help="kolik požadavků naráz")
    args = parser.parse_args(argv)
    if bool(args.cert) != bool(args.klic):
        parser.error("Certifikát a klíč patří k sobě – zadejte oba, nebo žádný.")
    return args


def configure(args) -> None:
    """Prostředí procesu: který vchod to je. Platí před souborem s nastavením."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.server")
    os.environ["OUTER_ENTRANCE"] = "True" if args.vchod == "vnejsi" else "False"
    if args.cert:
        os.environ["SERVER_HTTPS"] = "True"


def build(args):
    from cheroot import wsgi
    from django.core.wsgi import get_wsgi_application

    host, _, port = args.adresa.rpartition(":")
    server = wsgi.Server((host or "0.0.0.0", int(port)), get_wsgi_application(),
                         numthreads=args.vlakna, server_name="ftvs", request_queue_size=64,
                         timeout=30)
    if args.cert:
        from cheroot.ssl.builtin import BuiltinSSLAdapter

        server.ssl_adapter = BuiltinSSLAdapter(args.cert, args.klic)
        server.ssl_adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
    return server


def main(argv=None) -> int:
    args = parse(argv)
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    configure(args)
    server = build(args)
    for name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: server.stop())
    scheme = "https" if args.cert else "http"
    print(f"Vchod {args.vchod} běží na {scheme}://{args.adresa}", flush=True)
    try:
        server.start()
    except KeyboardInterrupt:
        server.stop()
    return 0


def _safe_output() -> None:
    """Výpis nesmí program shodit: znak, který okno nebo soubor neumí, se nahradí otazníkem."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):    # proud chybí nebo je nahrazený
            pass


if __name__ == "__main__":
    _safe_output()
    raise SystemExit(main())
