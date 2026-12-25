"""
Kdo to je? Rozpoznání klientů ze souboru (apps/ingest/matching.py).

Sama aplikace rozhodne jen tam, kde se nemůže splést. Dřív stačilo stejné jméno: hodnoty
jmenovce s jiným datem narození se zapsaly cizímu člověku a aplikace si to zapamatovala.
"""

from datetime import date, datetime

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.ingest import matching, review, services
from apps.ingest.models import ImportBatch
from apps.measurements.models import TestSession
from apps.subjects.models import Sport, Subject, SubjectExternalId
from apps.subjects.services import create_subject
from tests.test_vald import cmj, forcedecks, humantrak

DEN = datetime(2026, 8, 21, 11, 36)


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    sport = Sport.objects.create(organization=org, name="Lední hokej", code="hokej")
    return {"org": org, "user": user, "sport": sport}


def klient(lab, first, last, birth, **extra):
    return create_subject(lab["org"], {
        "first_name": first, "last_name": last, "birth_date": birth, "sex": "M",
        "level": "trained", "sport": lab["sport"], **extra})


def soubor(lab, *lide, name="export.xlsx", target=None, den=DEN):
    """lide: (jméno, číslo ve VALD, datum narození)"""
    data = forcedecks([(jmeno, cislo, narozen, den, "Trial 1", cmj(30 + i))
                       for i, (jmeno, cislo, narozen) in enumerate(lide)])
    return services.stage_file(uploaded_file=SimpleUploadedFile(name, data), user=lab["user"],
                               organization=lab["org"], target=target)


def osoby(lab, batch, **kwargs):
    return {p.hint: p for p in matching.people(batch, lab["user"], **kwargs)}


# --- co je jisté ------------------------------------------------------------------------

def test_jmeno_a_datum_narozeni_je_jista_shoda_i_v_jinem_poradi(lab):
    petr = klient(lab, "Petr", "Novák", date(2003, 5, 19))
    batch = soubor(lab, ("Novák Petr", "v-1", "19.05.2003"))
    (osoba,) = osoby(lab, batch).values()
    assert osoba.sure and osoba.subject == petr and osoba.why == "jméno a datum narození"
    assert batch.staged.first().subject == petr
    # po uložení ho aplikace pozná i podle čísla z přístroje
    services.commit_batch(batch, user=lab["user"])
    dalsi = soubor(lab, ("P. Novák", "v-1", ""), name="b.xlsx")
    assert osoby(lab, dalsi)["P. Novák"].why == "číslo klienta v přístroji"


def test_jmenovec_s_jinym_datem_narozeni_se_sam_neprirazuje(lab):
    stary = klient(lab, "Adam", "Smyšlený", date(2010, 3, 2))
    batch = soubor(lab, ("Adam Smyšlený", "v-500", "14.06.1995"))
    osoba = osoby(lab, batch)["Adam Smyšlený"]
    assert not osoba.sure and osoba.choice == ""           # musí odpovědět člověk
    (nabidka,) = osoba.candidates
    assert nabidka.subject == stary and nabidka.same_birth is False
    assert "stejné jméno" in nabidka.why and "jiné datum narození (2. 3. 2010)" in nabidka.why
    assert batch.staged.first().subject is None
    _, result = review.process(batch, lab["user"])
    assert result is None and not SubjectExternalId.objects.filter(value="v-500").exists()


def test_bez_data_v_aplikaci_rozhodne_rok_narozeni(lab):
    podle_roku = Subject.objects.create(organization=lab["org"], code="FTVS-0100", birth_year=2010)
    assert matching.same_birth(podle_roku, date(2010, 3, 2)) is None
    assert matching.same_birth(podle_roku, date(1995, 3, 2)) is False
    assert matching.same_birth(Subject(birth_year=None), date(1995, 3, 2)) is None
    assert matching.same_birth(podle_roku, None) is None


def test_cizi_jmeno_pod_znamym_cislem_se_zepta(lab):
    """Přečíslovaný přístroj, nebo dřívější omyl: číslo sedí, ale jméno je úplně jiné."""
    adam = klient(lab, "Adam", "Smyšlený", date(2010, 3, 2))
    SubjectExternalId.objects.create(subject=adam, system="vald", value="v-1")
    batch = soubor(lab, ("Karel Jiný", "v-1", "01.01.2001"))
    osoba = osoby(lab, batch)["Karel Jiný"]
    assert not osoba.sure and osoba.choice == ""
    assert osoba.candidates[0].subject == adam
    assert osoba.candidates[0].why == "stejné číslo v přístroji, ale jiné jméno"
    # překlep nebo zkratka pod známým číslem nevadí
    preklep = soubor(lab, ("Adam Smyslenny", "v-1", ""), name="b.xlsx")
    assert osoby(lab, preklep)["Adam Smyslenny"].sure


def test_podoba_jmena_kterou_nekdo_potvrdil_uz_se_nepta(lab):
    eva = klient(lab, "Eva", "Svobodová", date(2004, 2, 2))
    batch = soubor(lab, ("Eva Nováková", "v-9", "02.02.2004"))
    services.apply_assignments(batch, {"vald:v-9": eva.pk}, lab["user"])
    services.commit_batch(batch, user=lab["user"])
    dalsi = soubor(lab, ("Eva Nováková", "v-9", "02.02.2004"), name="b.xlsx",
                   den=datetime(2026, 8, 28, 9))
    assert osoby(lab, dalsi)["Eva Nováková"].sure


def test_jen_jmeno_staci_kdyz_ma_ten_den_testovani(lab):
    petr = klient(lab, "Petr", "Novák", date(2003, 5, 19))
    data = humantrak([("Petr Novak", datetime(2026, 8, 24), "14:28", "5", "30")])

    def nahraj(name):
        return services.stage_file(uploaded_file=SimpleUploadedFile(name, data),
                                   user=lab["user"], organization=lab["org"])

    batch = nahraj("box.xlsx")
    osoba = osoby(lab, batch)["Petr Novak"]
    assert not osoba.sure and osoba.choice == str(petr.pk)      # nabídnutý, ale zeptá se
    assert "datum narození nejde ověřit" in osoba.why
    TestSession.objects.create(organization=lab["org"], subject=petr, date=date(2026, 8, 24))
    osoba = osoby(lab, batch)["Petr Novak"]
    assert osoba.sure and "naplánované" in osoba.why


def test_dva_stejna_jmena_nabidne_oba_a_nic_nepredvoli(lab):
    prvni = klient(lab, "Jan", "Novák", date(2000, 1, 1))
    druhy = klient(lab, "Jan", "Novák", date(2002, 2, 2))
    batch = soubor(lab, ("Jan Novák", "", ""))
    osoba = osoby(lab, batch)["Jan Novák"]
    assert not osoba.sure and osoba.choice == ""
    assert {c.subject for c in osoba.candidates} == {prvni, druhy}
    # testování ten den má jen jeden z nich → nabídne ho první, ale pořád se zeptá
    TestSession.objects.create(organization=lab["org"], subject=druhy, date=DEN.date())
    osoba = osoby(lab, batch)["Jan Novák"]
    assert not osoba.sure and osoba.candidates[0].subject == druhy


# --- překlepy, tituly, nikdo podobný --------------------------------------------------------

def test_preklep_se_najde_v_cele_databazi_ne_jen_mezi_naplanovanymi(lab):
    petr = klient(lab, "Petr", "Pokusný", date(2011, 1, 21))
    klient(lab, "Pavel", "Jiný", date(2011, 1, 22))
    batch = soubor(lab, ("Peter Pokusny", "v-8", "21.01.2011"))
    osoba = osoby(lab, batch)["Peter Pokusny"]
    assert not osoba.sure and osoba.choice == str(petr.pk)
    assert [c.subject for c in osoba.candidates] == [petr]
    assert osoba.why == "podobné jméno, stejné datum narození"


def test_nikdo_podobny_znamena_novy_klient(lab):
    klient(lab, "Petr", "Pokusný", date(2011, 1, 21))
    osoba = osoby(lab, soubor(lab, ("Ondřej Nový", "v-99", "07.07.2010")))["Ondřej Nový"]
    assert osoba.candidates == [] and osoba.choice == matching.NEW


def test_podobne_jmeno_s_jinym_datem_narozeni_neotravuje(lab):
    """Novák × Nováček s jiným datem narození jsou dva lidé – nabídka by jen mátla."""
    klient(lab, "Jan", "Nováček", date(2000, 1, 1))
    osoba = osoby(lab, soubor(lab, ("Jan Novák", "v-5", "05.05.2005")))["Jan Novák"]
    assert osoba.candidates == [] and osoba.choice == matching.NEW


@pytest.mark.parametrize("a, b, nejmene, nejvys", [
    ("Jan Novák", "Novák Jan", 1, 1),
    ("Novák, Jan", "Ing. Jan Novák", 1, 1),
    ("Eva Nováková-Malá", "Eva Nováková", 0.9, 0.99),
    ("Peter Pokusny", "Petr Pokusný", 0.9, 0.99),
    ("Jan Novák", "Jan Novotný", 0, 0.79),
    ("Jan Novák", "Petr Svoboda", 0, 0.5),
    ("Jan Novák", "Novák", 0, 0.6),
    ("", "Novák", 0, 0),
])
def test_podobnost_jmen(a, b, nejmene, nejvys):
    assert nejmene <= matching.similarity(matching.tokens(a), matching.tokens(b)) <= nejvys


# --- odkud se nahrávalo, rozsah účtu ------------------------------------------------------------

def test_nahrano_od_klienta_a_soubor_bez_jmena(lab):
    adam = klient(lab, "Adam", "Smyšlený", date(2010, 3, 2))
    target = {"subject": adam.pk, "den": "2026-08-21"}
    cizi = osoby(lab, soubor(lab, ("Karel Jiný", "v-3", "")), target=target)["Karel Jiný"]
    assert not cizi.sure and cizi.choice == ""                # jiné jméno – musí to říct člověk
    assert cizi.candidates[0].subject == adam
    assert "nahráváte k jeho testování" in cizi.candidates[0].why
    podobny = osoby(lab, soubor(lab, ("Adam Smyslenny", "v-4", ""), name="b.xlsx"),
                    target=target)["Adam Smyslenny"]
    assert podobny.choice == str(adam.pk)


def test_klient_mimo_rozsah_uctu(lab):
    tenis = Sport.objects.create(organization=lab["org"], name="Tenis", code="tenis")
    adam = klient(lab, "Adam", "Smyšlený", date(2010, 3, 2))
    omezeny = User.objects.create(username="tenis", organization=lab["org"], role=Role.LAB)
    access.grant(omezeny, configured=True, all_sports=False)
    omezeny.access.sports.set([tenis])
    access.forget(omezeny)
    batch = services.stage_file(
        uploaded_file=SimpleUploadedFile("a.xlsx", forcedecks([
            ("Adam Smyšlený", "v-1", "02.03.2010", DEN, "Trial 1", cmj(30)),
            ("Ondřej Nový", "v-2", "07.07.2010", DEN, "Trial 1", cmj(31))])),
        user=omezeny, organization=lab["org"])
    found = {p.hint: p for p in matching.people(batch, omezeny)}
    assert found["Adam Smyšlený"].outside and found["Adam Smyšlený"].name == ""
    kontrola = review.build(batch, omezeny)
    assert not kontrola.clear and not kontrola.new_allowed
    volby = {p.hint: p.choice for p in kontrola.people}
    assert volby == {"Adam Smyšlený": matching.SKIP, "Ondřej Nový": ""}   # nového nezakládá
    assert not review.answer(kontrola, {"kdo_vald:v-2": "novy"}, omezeny)
    assert "přístupem ke všem" in kontrola.errors["vald:v-2"]
    assert adam.sessions.count() == 0


def test_bez_prava_na_jmena_se_neprozradi_podobny_klient(lab):
    klient(lab, "Petr", "Pokusný", date(2011, 1, 21))
    bez_jmen = User.objects.create(username="kody", organization=lab["org"], role=Role.LAB)
    access.grant(bez_jmen, configured=True, names=False)
    access.forget(bez_jmen)
    batch = soubor(lab, ("Peter Pokusny", "v-8", "21.01.2011"), ("Petr Pokusný", "v-7", "21.01.2011"))
    found = {p.hint: p for p in matching.people(batch, bez_jmen)}
    assert found["Peter Pokusny"].candidates == []
    assert found["Petr Pokusný"].sure and found["Petr Pokusný"].name == "FTVS-0001"


def test_objednavka_jmenovce_nezalozi_testovani_cizimu(lab):
    """Stejné pravidlo při schválení objednávky: jméno nestačí, když datum narození nesedí."""
    from types import SimpleNamespace

    from apps.booking.services import match

    adam = klient(lab, "Adam", "Smyšlený", date(2010, 3, 2))
    jmenovec = SimpleNamespace(full_name="Adam Smyšlený", birth_date=date(1995, 6, 14))
    assert match(jmenovec, lab["org"]) == (None, "")
    tentyz = SimpleNamespace(full_name="Adam Smyšlený", birth_date=date(2010, 3, 2))
    assert match(tentyz, lab["org"]) == (adam, "jméno a datum narození")
    assert ImportBatch.objects.count() == 0
