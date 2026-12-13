"""
Druhý krok přihlášení: kód z telefonu (TOTP podle RFC 6238).

Účet si v aplikaci pro kódy (Google Authenticator, Microsoft Authenticator, Aegis…) načte
QR kód; ta pak každých 30 sekund ukáže nový šestimístný kód. Na vnějším vchodu
(apps/core/entrance.py) je kód povinný vždy, v laboratoři jen s TWO_FACTOR_INSIDE.

- Tajemství se ukládá šifrovaně (klíč odvozený z DJANGO_SECRET_KEY) a platí až po potvrzení
  prvním kódem.
- Kód jde použít jen jednou (poslední použitý krok), po pěti chybách se účet na čtvrt
  hodiny zamkne – hádat kód tak nejde.
- Nastavit kód jde jen tam, kde to nedává výhodu zloději hesla: v laboratoři, zvenku jen
  ve zkušebním provozu se smyšlenými daty.
- Záložní kódy nejsou: kdo přijde o telefon, tomu kód zruší správce (Kolegové, jen
  z laboratoře) nebo příkaz „manage.py dvoufaktor“ na serveru.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import entrance

DIGITS = 6
PERIOD = 30                 # sekund na jeden kód
WINDOW = 1                  # přijme i sousední krok (hodiny telefonu se smějí lišit o půl minuty)
MAX_FAILURES = 5
LOCK_MINUTES = 15
PENDING_SECONDS = 300       # jak dlouho po zadání hesla jde zadat kód
PENDING_KEY = "dvoufaktor_cekani"    # relace: účet prošel heslem a čeká na kód
VERIFIED_KEY = "dvoufaktor"          # relace: kdy byl kód ověřen
ISSUER = "Funkční testování FTVS"

# Bez ověřeného kódu smí přihlášený jen sem (nastavit si kód, odhlásit se).
OPEN_PATHS = ("/ucet/odhlaseni/", "/ucet/dvoufaktor/", "/ucet/overeni/", "/static/", "/zdravi/")

WRONG = "Kód nesedí. Zadejte ten, který aplikace v telefonu ukazuje právě teď."
USED = "Tenhle kód už byl použit. Počkejte, až aplikace v telefonu ukáže další."
NO_DEVICE_OUTSIDE = ("Z internetu se přihlásíte až s kódem z telefonu. Nastavte si ho "
                     "z počítače v laboratoři: Můj účet → Kód z telefonu.")
PORTAL_OUTSIDE = ("Z internetu se přihlašují jen účty laboratoře a jen k nastavení. "
                  "Portál sportovce a trenéra je dostupný v laboratoři.")


# --- výpočet kódu ------------------------------------------------------------------------

def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def step_at(moment: float | None = None) -> int:
    return int((time.time() if moment is None else moment) // PERIOD)


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def clean_code(text) -> str:
    return "".join(ch for ch in str(text or "") if ch.isdigit())


def matching_step(secret: str, code, *, moment: float | None = None) -> int | None:
    """Krok, ke kterému kód patří (teď nebo sousední); None = kód nesedí."""
    code = clean_code(code)
    if len(code) != DIGITS:
        return None
    now = step_at(moment)
    found = None
    for step in range(now - WINDOW, now + WINDOW + 1):
        if hmac.compare_digest(code_at(secret, step), code):
            found = step
    return found


# --- tajemství v databázi ----------------------------------------------------------------

def _cipher():
    from cryptography.fernet import Fernet

    digest = hashlib.sha256(b"ftvs-kod-z-telefonu:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _encrypt(secret: str) -> str:
    return _cipher().encrypt(secret.encode()).decode()


def secret_of(record) -> str:
    """Tajemství záznamu; prázdné, když ho nejde přečíst (změnil se klíč instalace)."""
    from cryptography.fernet import InvalidToken

    try:
        return _cipher().decrypt(record.secret.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def _record(user):
    from .models import TwoFactor

    return TwoFactor.objects.filter(user=user).first()


def device(user):
    """Potvrzený kód z telefonu účtu, nebo None."""
    record = _record(user)
    return record if record is not None and record.confirmed_at else None


def is_set(user) -> bool:
    return device(user) is not None


def start(user):
    """Začne nastavení: nové tajemství čekající na potvrzení. Potvrzené se nepřepíše."""
    from .models import TwoFactor

    record = _record(user)
    if record is not None and record.confirmed_at:
        return record
    secret = _encrypt(new_secret())
    if record is None:
        return TwoFactor.objects.create(user=user, secret=secret)
    record.secret, record.failures, record.locked_until, record.last_step = secret, 0, None, 0
    record.save()
    return record


def pending(user):
    """Rozpracované nastavení (tajemství ještě nepotvrzené kódem), nebo None."""
    record = _record(user)
    return record if record is not None and not record.confirmed_at else None


def cancel(user) -> bool:
    """Zruší kód z telefonu účtu (i rozpracované nastavení)."""
    from .models import TwoFactor

    deleted, _ = TwoFactor.objects.filter(user=user).delete()
    return bool(deleted)


def locked_minutes(record) -> int:
    """Kolik minut je ještě účet zamčený po chybných kódech (0 = není)."""
    if record is None or record.locked_until is None:
        return 0
    left = (record.locked_until - timezone.now()).total_seconds()
    return max(0, int(left // 60) + 1) if left > 0 else 0


def lock_text(minutes: int) -> str:
    return (f"Příliš mnoho chybných kódů. Zkuste to znovu za {minutes} min; "
            "když nemáte telefon, požádejte správce o zrušení kódu.")


def check(user, code, *, confirming: bool = False, moment: float | None = None):
    """
    Ověří kód: (True, "") nebo (False, proč). Při ``confirming`` se ověřuje rozpracované
    nastavení a úspěch ho potvrdí. Úspěšný kód se zapíše jako použitý, chyba se počítá.
    """
    from .models import TwoFactor

    with transaction.atomic():
        record = TwoFactor.objects.select_for_update().filter(user=user).first()
        if record is None or bool(record.confirmed_at) == confirming:
            return False, WRONG
        if (minutes := locked_minutes(record)):
            return False, lock_text(minutes)
        if record.locked_until is not None:           # zámek vypršel – počítá se znovu
            record.locked_until, record.failures = None, 0
        secret = secret_of(record)
        step = matching_step(secret, code, moment=moment) if secret else None
        if step is not None and step <= record.last_step:
            record.save(update_fields=["locked_until", "failures", "updated_at"])
            return False, USED
        if step is None:
            record.failures += 1
            message = WRONG
            if record.failures >= MAX_FAILURES:
                record.locked_until = timezone.now() + timedelta(minutes=LOCK_MINUTES)
                record.failures = 0
                message = lock_text(LOCK_MINUTES)
            record.save(update_fields=["locked_until", "failures", "updated_at"])
            return False, message
        record.last_step, record.failures, record.locked_until = step, 0, None
        if confirming:
            record.confirmed_at = timezone.now()
        record.save()
        return True, ""


# --- QR kód ------------------------------------------------------------------------------

def uri(user, secret: str) -> str:
    """Adresa otpauth://, kterou aplikace v telefonu přečte z QR kódu."""
    label = quote(f"{ISSUER}:{user.get_username()}")
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD}")


def qr_svg(text: str) -> str:
    import io

    import segno

    buffer = io.BytesIO()
    segno.make(text, error="m").save(buffer, kind="svg", scale=5, border=2, xmldecl=False,
                                    svgns=True, nl=False, dark="#000", light="#fff")
    return buffer.getvalue().decode()


def spaced(secret: str) -> str:
    """Tajemství po čtveřicích – pro ruční opsání do telefonu."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))


# --- kdy se kód chce ---------------------------------------------------------------------

def enforced() -> bool:
    """Chce se kód při přihlášení na tomhle vchodu?"""
    return entrance.is_outer() or bool(settings.TWO_FACTOR_INSIDE)


def offered() -> bool:
    """Má smysl kód nabízet k nastavení? (instalace má vnější vchod, nebo ho chce i uvnitř)"""
    return entrance.has_outer() or bool(settings.TWO_FACTOR_INSIDE)


def exempt(user) -> bool:
    """Portál sportovce a trenéra kód nemá (z internetu se do něj stejně nedá)."""
    from . import access

    return user.role in access.PORTAL_ROLES and not user.is_superuser


def may_set_up_here() -> bool:
    """Nastavit kód jde v laboratoři; zvenku jen ve zkušebním provozu se smyšlenými daty."""
    return not entrance.is_outer() or bool(settings.DEMO_MODE)


def verified(request) -> bool:
    return bool(request.session.get(VERIFIED_KEY))


def mark_verified(request) -> None:
    request.session[VERIFIED_KEY] = int(time.time())


def remember_pending(request, user, backend: str, next_url: str) -> None:
    """Heslo sedí; účet se přihlásí až po kódu. Do relace jde jen kdo a kdy."""
    request.session[PENDING_KEY] = {"user": user.pk, "backend": backend, "next": next_url,
                                    "at": int(time.time())}


def pending_login(request):
    """(účet, backend, kam dál) čekající na kód, nebo None, když nic nečeká či to vypršelo."""
    from .models import User

    data = request.session.get(PENDING_KEY) or {}
    if not data or time.time() - data.get("at", 0) > PENDING_SECONDS:
        request.session.pop(PENDING_KEY, None)
        return None
    user = User.objects.filter(pk=data.get("user"), is_active=True).first()
    if user is None:
        request.session.pop(PENDING_KEY, None)
        return None
    return user, data.get("backend") or "django.contrib.auth.backends.ModelBackend", data.get("next") or ""
