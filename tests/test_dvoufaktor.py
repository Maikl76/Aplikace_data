"""
Přihlášení heslem a kódem z telefonu (apps/core/two_factor.py).

Na vnějším vchodu (z internetu) heslo samo nestačí nikdy; v laboratoři jen s TWO_FACTOR_INSIDE.
Kód se nastavuje v laboratoři (Můj účet), jde použít jednou, po pěti chybách se zamkne
a ztracený telefon řeší správce nebo příkaz na serveru.
"""

import base64
import io
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.core import two_factor
from apps.core.models import AuditLog, Organization, Role, TwoFactor, User
from tests.test_vchody import outer

HESLO = "dlouhe-heslo-pro-zkousku-1"


@pytest.fixture
def people(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    made = {}
    for username, role in (("spravce", Role.ADMIN), ("metodik", Role.METHODOLOGIST),
                           ("sportovec", Role.ATHLETE)):
        user = User.objects.create(username=username, organization=org, role=role,
                                   is_staff=role == Role.ADMIN)
        user.set_password(HESLO)
        user.save()
        made[username] = user
    return made


def _secret(user) -> str:
    return two_factor.secret_of(TwoFactor.objects.get(user=user))


def _code(user, shift: int = 0) -> str:
    return two_factor.code_at(_secret(user), two_factor.step_at() + shift)


def _enroll(user) -> str:
    """Účet s nastaveným kódem; vrátí tajemství."""
    record = two_factor.start(user)
    secret = two_factor.secret_of(record)
    assert two_factor.check(user, two_factor.code_at(secret, two_factor.step_at() - 1),
                            confirming=True) == (True, "")
    return secret


def _login(client, username="metodik", password=HESLO):
    return client.post("/ucet/prihlaseni/", {"username": username, "password": password})


# --- výpočet --------------------------------------------------------------------------------

def test_kod_odpovida_rfc_6238():
    secret = base64.b32encode(b"12345678901234567890").decode()
    for moment, eight in ((59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
                          (1234567890, "89005924"), (2000000000, "69279037")):
        assert two_factor.code_at(secret, two_factor.step_at(moment)) == eight[-6:]
    assert two_factor.matching_step(secret, "287 082", moment=59) == 1
    assert two_factor.matching_step(secret, "287082", moment=59 + 30) == 1     # o krok později
    assert two_factor.matching_step(secret, "287082", moment=59 + 90) is None  # už ne
    assert two_factor.matching_step(secret, "28708", moment=59) is None
    assert two_factor.matching_step(secret, "", moment=59) is None


def test_tajemstvi_je_v_databazi_sifrovane(people, settings):
    secret = _enroll(people["metodik"])
    stored = TwoFactor.objects.get(user=people["metodik"]).secret
    assert secret not in stored and len(secret) == 32
    uri = two_factor.uri(people["metodik"], secret)
    assert uri.startswith("otpauth://totp/") and f"secret={secret}" in uri and "metodik" in uri
    assert two_factor.qr_svg(uri).startswith("<svg")
    # po změně klíče instalace tajemství nejde přečíst – kód pak prostě nesedí, nic nespadne
    settings.SECRET_KEY = "jiny-klic-instalace-" + "x" * 40
    assert _secret(people["metodik"]) == ""
    assert two_factor.check(people["metodik"], "123456") == (False, two_factor.WRONG)


# --- nastavení v laboratoři ----------------------------------------------------------------

def test_bez_vnejsiho_vchodu_se_kod_nenabizi(people, client):
    client.force_login(people["metodik"])
    assert "data-kod-z-telefonu" not in client.get("/ucet/").content.decode()
    assert client.get("/ucet/dvoufaktor/").status_code == 302
    assert not two_factor.offered() and not two_factor.enforced()
    # a přihlášení je jako dřív: heslo stačí
    fresh = Client()
    response = _login(fresh)
    assert response.status_code == 302 and response["Location"] == "/"
    assert fresh.get("/ucet/").status_code == 200


def test_nastaveni_kodu_v_laboratori(people, client, settings):
    settings.OUTER_URL = "https://ftvs.example.cz"
    user = people["metodik"]
    client.force_login(user)
    account = client.get("/ucet/").content.decode()
    assert "data-kod-z-telefonu" in account and "není nastavený" in account
    assert "https://ftvs.example.cz" in account
    page = client.get("/ucet/dvoufaktor/").content.decode()
    assert 'data-kod="neni"' in page
    # začít jde jen s heslem k účtu
    response = client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": "spatne"})
    assert response.status_code == 400 and not TwoFactor.objects.exists()
    assert client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO}).status_code == 302
    page = client.get("/ucet/dvoufaktor/").content.decode()
    assert 'data-kod="ceka"' in page and "data-qr" in page
    assert two_factor.spaced(_secret(user)) in page
    assert not two_factor.is_set(user)                         # dokud ho nepotvrdí kódem, neplatí
    response = client.post("/ucet/dvoufaktor/", {"akce": "potvrdit", "kod": "000000"})
    assert response.status_code == 400 and not two_factor.is_set(user)
    assert client.post("/ucet/dvoufaktor/", {"akce": "potvrdit", "kod": _code(user)}).status_code == 302
    assert two_factor.is_set(user)
    page = client.get("/ucet/dvoufaktor/").content.decode()
    assert 'data-kod="nastaven"' in page and "data-qr" not in page   # QR kód už se neukáže
    assert _secret(user) not in page and two_factor.spaced(_secret(user)) not in page
    assert AuditLog.objects.filter(detail__akce="kód z telefonu nastaven").count() == 1
    assert "nastavený" in client.get("/ucet/").content.decode()


def test_zruseni_kodu_chce_heslo(people, client, settings):
    settings.OUTER_URL = "https://ftvs.example.cz"
    user = people["metodik"]
    _enroll(user)
    client.force_login(user)
    assert client.post("/ucet/dvoufaktor/", {"akce": "zrusit", "heslo": "spatne"}).status_code == 400
    assert two_factor.is_set(user)
    assert client.post("/ucet/dvoufaktor/", {"akce": "zrusit", "heslo": HESLO}).status_code == 302
    assert not TwoFactor.objects.filter(user=user).exists()
    assert AuditLog.objects.filter(detail__akce="kód z telefonu zrušen").count() == 1


def test_rozpracovane_nastaveni_jde_zahodit_a_potvrzene_neprepsat(people, client, settings):
    settings.OUTER_URL = "https://ftvs.example.cz"
    user = people["metodik"]
    client.force_login(user)
    client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO})
    first = _secret(user)
    client.post("/ucet/dvoufaktor/", {"akce": "zahodit"})
    assert not TwoFactor.objects.filter(user=user).exists()
    secret = _enroll(user)
    assert secret != first
    client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO})   # potvrzený se nepřepíše
    assert _secret(user) == secret and two_factor.is_set(user)
    client.post("/ucet/dvoufaktor/", {"akce": "zahodit"})                 # ani nezahodí
    assert two_factor.is_set(user)


# --- vnější vchod --------------------------------------------------------------------------

def test_zvenku_heslo_nestaci(people, settings):
    user = people["metodik"]
    _enroll(user)
    with outer(settings):
        client = Client()
        response = _login(client)
        assert response.status_code == 302 and response["Location"] == "/ucet/overeni/"
        assert "_auth_user_id" not in client.session              # po hesle ještě přihlášen není
        assert client.get("/nastaveni/").status_code == 302
        page = client.get("/ucet/overeni/")
        assert page.status_code == 200 and "metodik" in page.content.decode()
        response = client.post("/ucet/overeni/", {"kod": "000000"})
        assert response.status_code == 400 and two_factor.WRONG in response.content.decode()
        assert "_auth_user_id" not in client.session
        response = client.post("/ucet/overeni/", {"kod": _code(user)})
        assert response.status_code == 302
        assert client.session["_auth_user_id"] == str(user.pk)
        assert client.get("/sporty/produkty/").status_code == 200
        assert client.get("/klienti/").status_code == 403       # a dál jen metodika a články


def test_kod_jde_pouzit_jen_jednou(people, settings):
    user = people["metodik"]
    _enroll(user)
    code = _code(user)
    with outer(settings):
        first = Client()
        _login(first)
        assert first.post("/ucet/overeni/", {"kod": code}).status_code == 302
        second = Client()                                         # někdo kód odkoukal
        _login(second)
        response = second.post("/ucet/overeni/", {"kod": code})
        assert response.status_code == 400 and two_factor.USED in response.content.decode()
        assert "_auth_user_id" not in second.session


def test_po_peti_chybach_se_kod_zamkne(people, settings):
    user = people["metodik"]
    _enroll(user)
    with outer(settings):
        client = Client()
        _login(client)
        for _ in range(two_factor.MAX_FAILURES - 1):
            assert two_factor.WRONG in client.post("/ucet/overeni/", {"kod": "111111"}).content.decode()
        locked = client.post("/ucet/overeni/", {"kod": "111111"}).content.decode()
        assert "Příliš mnoho chybných kódů" in locked
        # zamčeno: nepomůže ani správný kód
        response = client.post("/ucet/overeni/", {"kod": _code(user, 1)})
        assert response.status_code == 400 and "_auth_user_id" not in client.session
        record = TwoFactor.objects.get(user=user)
        assert two_factor.locked_minutes(record) > 0
        record.locked_until = timezone.now() - timedelta(seconds=1)   # čtvrthodina uplynula
        record.save()
        assert client.post("/ucet/overeni/", {"kod": _code(user, 1)}).status_code == 302


def test_cekani_na_kod_vyprsi(people, settings, monkeypatch):
    user = people["metodik"]
    _enroll(user)
    with outer(settings):
        client = Client()
        _login(client)
        code = _code(user)
        real = two_factor.time.time
        monkeypatch.setattr(two_factor.time, "time", lambda: real() + two_factor.PENDING_SECONDS + 5)
        response = client.post("/ucet/overeni/", {"kod": code})
        assert response.status_code == 302 and response["Location"] == "/ucet/prihlaseni/"
        assert "_auth_user_id" not in client.session


def test_zvenku_bez_nastaveneho_kodu_se_neprihlasi(people, settings):
    with outer(settings):
        client = Client()
        response = _login(client)
        assert response.status_code == 200
        assert two_factor.NO_DEVICE_OUTSIDE in response.content.decode()
        assert "_auth_user_id" not in client.session
        # špatné heslo říká jen to, že nesedí – o kódu nic
        wrong = _login(Client(), password="spatne-heslo-123").content.decode()
        assert two_factor.NO_DEVICE_OUTSIDE not in wrong
        # nastavit si kód zvenku nejde ani přihlášenému bez kódu (takový je odhlášen)
        forced = Client()
        forced.force_login(people["metodik"])
        assert forced.get("/ucet/dvoufaktor/").status_code == 200   # stránku vidí…
        response = forced.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO})
        assert response.status_code == 400 and not TwoFactor.objects.exists()   # …ale nic nenastaví


def test_portal_se_zvenku_neprihlasi(people, settings):
    with outer(settings):
        response = _login(Client(), username="sportovec")
        assert response.status_code == 200
        assert two_factor.PORTAL_OUTSIDE in response.content.decode()


def test_ve_zkusebnim_provozu_jde_kod_nastavit_i_zvenku(people, settings):
    """Na PythonAnywhere přepnutém na vnější vchod (smyšlená data) si kód nastaví každý sám."""
    settings.DEMO_MODE = True
    user = people["metodik"]
    with outer(settings):
        client = Client()
        response = _login(client)
        assert response.status_code == 302                         # heslo ho pustí…
        for url in ("/", "/nastaveni/", "/clanky/"):
            response = client.get(url)                            # …ale jen k nastavení kódu
            assert response.status_code == 302 and response["Location"] == "/ucet/dvoufaktor/"
        assert "Než budete pokračovat" in client.get("/ucet/dvoufaktor/").content.decode()
        client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO})
        assert client.post("/ucet/dvoufaktor/", {"akce": "potvrdit", "kod": _code(user)}).status_code == 302
        assert client.get("/clanky/").status_code == 200
        # příště už heslo samo nestačí
        again = Client()
        assert _login(again)["Location"] == "/ucet/overeni/"


# --- kód i v laboratoři (TWO_FACTOR_INSIDE) -------------------------------------------------

def test_kod_povinny_i_v_laboratori(people, settings):
    settings.TWO_FACTOR_INSIDE = True
    user = people["metodik"]
    client = Client()
    assert _login(client).status_code == 302
    response = client.get("/klienti/")
    assert response.status_code == 302 and response["Location"] == "/ucet/dvoufaktor/"
    client.post("/ucet/dvoufaktor/", {"akce": "zacit", "heslo": HESLO})
    client.post("/ucet/dvoufaktor/", {"akce": "potvrdit", "kod": _code(user)})
    assert client.get("/klienti/").status_code == 200
    again = Client()
    assert _login(again)["Location"] == "/ucet/overeni/"
    assert again.post("/ucet/overeni/", {"kod": _code(user, 1)}).status_code == 302
    assert again.get("/klienti/").status_code == 200
    # portál klienta kód nemá
    athlete = Client()
    response = _login(athlete, username="sportovec")
    assert response.status_code == 302 and "/ucet/overeni/" not in response["Location"]


# --- ztracený telefon ----------------------------------------------------------------------

def test_spravce_zrusi_kod_kolegovi(people, client, settings):
    settings.OUTER_URL = "https://ftvs.example.cz"
    _enroll(people["metodik"])
    client.force_login(people["spravce"])
    url = f"/kolegove/{people['metodik'].pk}/"
    page = client.get(url).content.decode()
    assert "Zrušit kód z telefonu" in page and "Kód z telefonu je nastavený" in page
    client.post("/kolegove/", {"akce": "kod", "ucet": people["metodik"].pk})
    assert not TwoFactor.objects.filter(user=people["metodik"]).exists()
    assert AuditLog.objects.filter(detail__akce="kód z telefonu zrušen správcem").count() == 1
    page = client.get(url).content.decode()
    assert "Zrušit kód" not in page and "Kód z telefonu zatím není nastavený" in page


def test_dalsi_nastaveni_ukaze_vchod_a_kolik_uctu_ma_kod(people, client, settings):
    client.force_login(people["spravce"])
    # instalace jen v laboratoři: o přihlášení z internetu se nemluví
    assert "data-vchody" not in client.get("/nastaveni/dalsi/").content.decode()
    settings.OUTER_URL = "https://ftvs.example.cz"
    _enroll(people["metodik"])
    page = client.get("/nastaveni/dalsi/").content.decode()
    assert "data-vchody" in page and "https://ftvs.example.cz" in page
    assert "<strong>1 z 2</strong>" in page and "Kód se chce i v laboratoři." not in page


def test_prikaz_na_serveru_vypise_a_zrusi_kod(people):
    _enroll(people["spravce"])
    out = io.StringIO()
    call_command("dvoufaktor", stdout=out)
    assert "spravce" in out.getvalue() and "nastaven" in out.getvalue()
    out = io.StringIO()
    call_command("dvoufaktor", zrusit="spravce", stdout=out)
    assert "zrušený" in out.getvalue() and not TwoFactor.objects.exists()
    from django.core.management.base import CommandError

    with pytest.raises(CommandError):
        call_command("dvoufaktor", zrusit="nikdo")
