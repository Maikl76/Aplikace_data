"""
Nastavení pro server v laboratoři (server/sprava.py, docs/server.md).

Vychází z provozního nastavení (prod.py): bez skutečného tajného klíče a bez seznamu
adres se nespustí, ladicí režim je vypnutý. Liší se tím, že server pouští dva vchody
a každý z nich mluví jen jedním způsobem:

- vnitřní vchod (počítače v laboratoři) běžně přes http v síti laboratoře,
- vnější vchod (internet) vždy šifrovaně – buď má certifikát sám (SERVER_HTTPS),
  nebo před ním stojí brána fakulty, která šifrování ukončuje (SERVER_BEHIND_PROXY).

Obě hodnoty nastavuje každému vchodu hlídač serveru podle server.env.
"""

from .prod import *  # noqa: F403
from .prod import env

# Tenhle vchod mluví šifrovaně: má vlastní certifikát, nebo je za bránou s HTTPS.
SERVER_HTTPS = env.bool("SERVER_HTTPS", default=False)
SERVER_BEHIND_PROXY = env.bool("SERVER_BEHIND_PROXY", default=False)
_secure = SERVER_HTTPS or SERVER_BEHIND_PROXY

# Každý vchod poslouchá jen na jednom portu, takže se nepřesměrovává z http na https;
# vnější vchod bez šifrování hlídač vůbec nespustí.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = _secure
CSRF_COOKIE_SECURE = _secure
SECURE_HSTS_SECONDS = 31536000 if _secure else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
# Hlavičce „spojení bylo šifrované“ se věří jen tehdy, když ji posílá brána před serverem;
# jinak by si ji mohl dopsat kdokoli.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if SERVER_BEHIND_PROXY else None
