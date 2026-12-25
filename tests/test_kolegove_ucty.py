"""
Kolegové: smazání účtu a změna vlastního hesla.

- Smazat (jen správce): účet, který v aplikaci nic neudělal, zmizí z databáze celý.
  Účet s historií (audit, měření, zprávy…) se vyprázdní – nepřihlásí se, uvolní
  přihlašovací jméno, nemá e-mail, heslo, oprávnění ani členství, trenérovi se
  odvolá sdílení; zůstane jen jméno, aby historie řekla, kdo co udělal.
- Vlastní účet ani superuživatele smazat nejde; kdo není správce, nesmaže nic.
- Můj účet: změna hesla se starým heslem; tohle přihlášení zůstane, ostatní se
  odhlásí; klient a trenér mají Účet v portálu.
"""

from datetime import date

from django.contrib.auth import authenticate
from django.test import Client
from django.urls import reverse

from apps.core import access, colleagues
from apps.core.models import Access, AuditLog, Role, User
from apps.genetics.models import Domain
from apps.measurements.models import TestSession
from apps.subjects import accounts
from apps.subjects.models import Sharing
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

HESLO = "Velmi-dlouhe-heslo-2026"
NOVE = "Uplne-jine-heslo-77"


def _smazat(admin, user):
    return _client(admin).post(reverse("colleagues"), {"akce": "smazat", "ucet": user.pk})


def test_ucet_bez_historie_zmizi_cely(lab):  # noqa: F811
    novy = colleagues.create_colleague(lab["org"], role=Role.LAB, first_name="Omylem",
                                       last_name="Založený")
    pk = novy.pk
    assert colleagues.history_of(novy) == []
    response = _smazat(lab["admin"], novy)
    assert response.status_code == 302
    assert not User.objects.filter(pk=pk).exists() and not Access.objects.filter(user_id=pk)
    log = AuditLog.objects.get(action=AuditLog.Action.DELETE, object_id=str(pk))
    assert log.detail["kolega"] == "omylem.zalozeny" and log.detail["historie"] == []
    assert log.user == lab["admin"]


def test_ucet_s_historii_zustane_jen_jmeno(lab):  # noqa: F811
    kolega = colleagues.create_colleague(lab["org"], role=Role.METHODOLOGIST, first_name="Jan",
                                         last_name="Novák", email="jan.novak@example.org")
    kolega.set_password(HESLO)
    kolega.save()
    access.grant(kolega, configured=True)
    domain = Domain.objects.create(code="sila", name="Síla")
    domain.guarantors.add(kolega)
    domain.card_editors.add(kolega)
    session = TestSession.objects.create(organization=lab["org"], subject=lab["FTVS-0001"],
                                         date=date(2026, 4, 1), operator=kolega)
    _client(kolega).get(reverse("dashboard"))        # i jen procházení je v historii (audit)
    AuditLog.objects.create(user=kolega, action=AuditLog.Action.VIEW, object_type="Subject",
                            object_id="1")
    assert colleagues.history_of(kolega)

    _smazat(lab["admin"], kolega)
    kolega.refresh_from_db()
    assert kolega.is_deleted and not kolega.is_active and not kolega.has_usable_password()
    assert kolega.username == f"smazany-{kolega.pk}" and kolega.email == ""
    assert str(kolega) == "Jan Novák (smazaný účet)"
    assert not Access.objects.filter(user=kolega).exists()
    assert not domain.guarantors.exists() and not domain.card_editors.exists()
    # historie zůstala a ukazuje jméno
    session.refresh_from_db()
    assert session.operator == kolega
    assert AuditLog.objects.filter(user=kolega).exists()
    # nepřihlásí se, z Kolegů zmizel, jméno jde použít pro nový účet
    assert authenticate(username="jan.novak", password=HESLO) is None
    page = _client(lab["admin"]).get(reverse("colleagues")).content.decode()
    assert "jan.novak" not in page and "Jan Novák" not in page
    znovu = colleagues.create_colleague(lab["org"], role=Role.LAB, first_name="Jan",
                                        last_name="Novák", username="jan.novak")
    assert znovu.pk != kolega.pk
    log = AuditLog.objects.get(action=AuditLog.Action.DELETE, object_id=str(kolega.pk))
    assert log.detail["kolega"] == "jan.novak" and log.detail["historie"]


def test_smazany_trener_prijde_o_sdileni(lab):  # noqa: F811
    trener = colleagues.create_colleague(lab["org"], role=Role.COACH, first_name="Tomáš",
                                         last_name="Trenér")
    sharing = Sharing.objects.create(subject=lab["FTVS-0001"], coach=trener,
                                     status=Sharing.Status.ACTIVE)
    assert trener in accounts.coaches(lab["org"])
    _smazat(lab["admin"], trener)
    sharing.refresh_from_db()
    assert sharing.status == Sharing.Status.REVOKED and sharing.decided_by == lab["admin"]
    assert "smazán" in sharing.note
    assert trener not in accounts.coaches(lab["org"])
    assert User.objects.get(pk=trener.pk).is_deleted       # sdílení je historie – účet zůstal


def test_sebe_superuzivatele_ani_bez_prav_smazat_nejde(lab):  # noqa: F811
    admin = lab["admin"]
    _smazat(admin, admin)
    assert User.objects.filter(pk=admin.pk, deleted_at__isnull=True).exists()
    root = User.objects.create(username="root", organization=lab["org"], role=Role.ADMIN,
                               is_superuser=True)
    _smazat(admin, root)
    assert not User.objects.get(pk=root.pk).is_deleted
    # tlačítko Smazat u vlastního účtu ani u superuživatele není, u ostatních ano
    laborant = _user(lab["org"], Role.LAB, "laborant")
    for person, offered in ((admin, False), (root, False), (laborant, True)):
        page = _client(admin).get(reverse("colleague", args=[person.pk])).content.decode()
        assert ('value="smazat"' in page) is offered, person
    obet = _user(lab["org"], Role.LAB, "obet")
    assert _smazat(laborant, obet).status_code == 403
    assert not User.objects.get(pk=obet.pk).is_deleted


def test_zmena_hesla_v_muj_ucet(lab):  # noqa: F811
    laborant = _user(lab["org"], Role.LAB, "laborant")
    laborant.set_password(HESLO)
    laborant.save()
    client, jinde = Client(), Client()
    assert client.login(username="laborant", password=HESLO)
    assert jinde.login(username="laborant", password=HESLO)
    page = client.get(reverse("my_account")).content.decode()
    assert "Změnit heslo" in page and "laborant" in page and "12 znaků" in page

    spatne = client.post(reverse("my_account"), {"old_password": "spatne", "new_password1": NOVE,
                                                 "new_password2": NOVE})
    assert spatne.status_code == 200
    assert authenticate(username="laborant", password=HESLO) is not None
    kratke = client.post(reverse("my_account"), {"old_password": HESLO, "new_password1": "kratke",
                                                 "new_password2": "kratke"})
    assert kratke.status_code == 200
    ok = client.post(reverse("my_account"), {"old_password": HESLO, "new_password1": NOVE,
                                             "new_password2": NOVE})
    assert ok.status_code == 302
    assert authenticate(username="laborant", password=NOVE) is not None
    assert authenticate(username="laborant", password=HESLO) is None
    assert client.get(reverse("dashboard")).status_code == 200          # tady přihlášen dál
    assert jinde.get(reverse("dashboard")).status_code == 302           # jinde odhlášen
    log = AuditLog.objects.filter(user=laborant, detail__akce="heslo změněno v Můj účet").get()
    assert HESLO not in str(log.detail) and NOVE not in str(log.detail)


def test_muj_ucet_pro_vsechny_role_laboratore_a_portal_jinde(lab):  # noqa: F811
    vyzkumnik = _user(lab["org"], Role.RESEARCHER, "vyzkumnik")   # jen čtení – heslo změní
    vyzkumnik.set_password(HESLO)
    vyzkumnik.save()
    client = _client(vyzkumnik)
    response = client.post(reverse("my_account"), {"old_password": HESLO, "new_password1": NOVE,
                                                   "new_password2": NOVE})
    assert response.status_code == 302
    assert authenticate(username="vyzkumnik", password=NOVE) is not None
    trener = _user(lab["org"], Role.COACH, "trener")
    response = _client(trener).get(reverse("my_account"))
    assert response.status_code == 302 and response["Location"] == reverse("portal_account")
    # odkaz na Můj účet je u jména v postranním panelu
    assert reverse("my_account") in _client(lab["admin"]).get(reverse("dashboard")).content.decode()


def test_historie_pocita_i_vazby_bez_zpetneho_nazvu(lab):  # noqa: F811
    """Vazby s related_name="+" (požádal o sdílení, naposledy nastavil přístup) jsou historie."""
    druhy = colleagues.create_colleague(lab["org"], role=Role.ADMIN, first_name="Druhý",
                                        last_name="Správce")
    assert colleagues.history_of(druhy) == []
    trener = _user(lab["org"], Role.COACH, "trener")
    Sharing.objects.create(subject=lab["FTVS-0001"], coach=trener, requested_by=druhy)
    assert colleagues.history_of(druhy) == ["sdílení s trenéry: 1"]
    kolega = _user(lab["org"], Role.LAB, "kolega", configured=True)
    Sharing.objects.filter(requested_by=druhy).delete()
    Access.objects.filter(user=kolega).update(updated_by=druhy)
    assert len(colleagues.history_of(druhy)) == 1
    _smazat(lab["admin"], druhy)
    assert User.objects.get(pk=druhy.pk).is_deleted        # jméno zůstalo u přístupu kolegy
    assert Access.objects.get(user=kolega).updated_by_id == druhy.pk

