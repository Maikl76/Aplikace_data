"""
Uložené texty: vlastní text nebo doporučení ze zprávy jde uložit a příště vložit.

- uloží se z pole vlevo, z okénka nové části i u hotové části; podruhé stejný nepřibude;
- nabídka má napřed vlastní texty, pak od kolegů, a jen ty, které na to místo patří;
- jméno ani kód klienta se do uloženého textu nedostane, na jeho čísla aplikace upozorní;
- mění a maže ho autor nebo správce; už napsaných zpráv se to netýká.
"""

from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.catalog import transfer
from apps.core import access
from apps.core.models import AuditLog, Organization, Role, User
from apps.reports import period, saved_texts
from apps.reports.models import Report, SavedText
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.test_zpravy_skladba import _draft
from tests.zpravy import Stranka

RADY = "Dvakrát týdně excentrický trénink.\nPřed tréninkem mobilita kotníků."
URL = "/zpravy/ulozene-texty/"


def _client(user):
    client = Client()
    client.force_login(user)
    client.user = user
    return client


def _kolega(lab, name="kolega", role=Role.LAB):  # noqa: F811
    return _client(User.objects.create(username=name, organization=lab["org"], role=role,
                                       first_name="Karla", last_name="Kolegová"))


@pytest.fixture
def s(lab):  # noqa: F811
    return Stranka(_client(lab["user"]), _draft(lab))


def _texty():
    return list(SavedText.objects.order_by("pk").values_list("kind", "title", "text"))


# --- uložit a vložit u zprávy --------------------------------------------------------------------

def test_doporuceni_se_ulozi_a_nabidne_v_dalsi_zprave(s, lab):  # noqa: F811
    page = s.client.get(reverse("report_detail", args=[s.report.pk])).content.decode()
    assert "Uložit pro další zprávy" in page and "<optgroup" not in page
    stav = s.uprav("ulozit-text", druh="rada", text=RADY + "\n\n")
    assert stav["hlaska"] == "Uloženo. Příště ho najdete ve výběru Vložit uložený text."
    assert _texty() == [("rada", "", RADY)]
    assert "excentrický trénink. (+ 1)" in stav["ulozene"] and "Moje texty" in stav["ulozene"]
    assert s.report.custom_note == "" and s.report.edit_steps == []      # zpráva se tím nemění
    # znovu totéž nepřibude
    assert "už mezi uloženými je" in s.uprav("ulozit-text", druh="rada",
                                             text=RADY.upper())["hlaska"]
    assert SavedText.objects.count() == 1
    # v jiné zprávě, i u kolegy
    page = _kolega(lab).get(reverse("report_detail", args=[s.report.pk])).content.decode()
    assert "Od kolegů" in page and 'data-text="Dvakrát týdně excentrický trénink.' in page
    log = AuditLog.objects.get(object_type="SavedText")
    assert log.action == AuditLog.Action.CREATE and "excentrický" in log.detail["nadpis"]


def test_vlastni_cast_se_ulozi_pri_pridani_i_u_hotove(s):
    okenko = s.client.get(s.adresa, {"okno": "pridat", "za": ""}).content.decode()
    assert "Uložit i pro další zprávy" in okenko and "data-vlozit" not in okenko
    data = {"v-nadpis": "Jak se připravit", "v-text": "Den předem bez těžkého tréninku."}
    stav = s.uprav("pridat", blok="text", za=s.cast("To hlavní"), ulozit="1", **data)
    assert stav["hlaska"].startswith("Uloženo.")
    assert _texty() == [("text", "Jak se připravit", "Den předem bez těžkého tréninku.")]
    assert "Den předem bez těžkého tréninku." in s.zprava(upravy=False)
    # bez zaškrtnutí se neuloží
    s.uprav("pridat", blok="text", za="", **{"v-nadpis": "Jiný", "v-text": "Jen teď."})
    assert SavedText.objects.count() == 1
    # nabídka v okénku; doporučení do ní nepatří
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    s.uprav("ulozit-text", druh="text", nadpis="Jak se připravit", text="Dost spánku.")
    okenko = s.client.get(s.adresa, {"okno": "pridat", "za": ""}).content.decode()
    assert 'data-nadpis="Jak se připravit" data-text="Dost spánku."' in okenko
    assert "Pít víc vody" not in okenko
    # dva texty pod stejným nadpisem jdou rozeznat
    assert ">Jak se připravit: Dost spánku.<" in okenko
    assert ">Jak se připravit: Den předem bez těžkého tréninku.<" in okenko


def test_kdyz_text_ulozit_nejde_neprida_se_ani_do_zpravy(s, lab):  # noqa: F811
    kod = lab["subject"].code
    chyba = s.odmitne("pridat", blok="text", za="", ulozit="1",
                      **{"v-nadpis": "Pro klienta", "v-text": f"{kod} ať odpočívá."})
    assert "jméno nebo kód klienta" in chyba
    assert not SavedText.objects.exists() and "ať odpočívá" not in s.zprava(upravy=False)
    assert s.report.edit_steps == []


@pytest.mark.parametrize(("druh", "text", "chyba"), [
    ("rada", "  \n ", "Napište text"),
    ("rada", "x" * 2001, "delší než 2000 znaků"),
    ("neco", "Text.", "Takový text uložit nejde"),
])
def test_co_ulozit_nejde(s, druh, text, chyba):
    assert chyba in s.odmitne("ulozit-text", druh=druh, text=text)
    assert not SavedText.objects.exists()


# --- cizí údaje v textu --------------------------------------------------------------------------

def test_jmeno_klienta_v_ulozenem_textu_byt_nesmi(s, lab, settings):  # noqa: F811
    from cryptography.fernet import Fernet

    from apps.subjects.models import SubjectIdentity

    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    identity = SubjectIdentity(subject=lab["subject"])
    identity.set_names("Adam", "Smyšlený")
    identity.save()
    for text in ("Adame, jen tak dál.", "Smyšlenému přidat sílu.", "Pro ADAMA"):
        assert "jméno nebo kód klienta" in s.odmitne("ulozit-text", druh="rada", text=text), text
    s.uprav("ulozit-text", druh="rada", text="Jen tak dál.")
    # kdo jména nevidí, nedozví se je ani zkoušením
    bez_jmen = _kolega(lab)
    access.grant(bez_jmen.user, names=False, reports_draft=True)
    Stranka(bez_jmen, s.report).uprav("ulozit-text", druh="rada", text="Adam je rychlý.")
    assert SavedText.objects.count() == 2


def test_na_cislo_klienta_upozorni_davky_ne(s):
    hlaska = s.uprav("ulozit-text", druh="rada", text="Skok 30,5 cm je málo.")["hlaska"]
    assert "je v něm číslo z výsledků tohohle klienta (30,5), u jiného by neplatilo" in hlaska
    hlaska = s.uprav("ulozit-text", druh="rada", text="Od roku 2026 třikrát týdně 40 minut a 1,6 g.")["hlaska"]
    assert "Pozor" not in hlaska


# --- přehled v Dalším nastavení -------------------------------------------------------------------

def test_prehled_uprava_a_smazani_jen_svych(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    s.uprav("formular", pole="custom_note", custom_note="Pít víc vody.")
    text = SavedText.objects.get()
    assert "Uložených je 1." in s.client.get("/zpravy/dalsi/").content.decode()
    kolega, spravce = _kolega(lab), _kolega(lab, "sprava", Role.ADMIN)
    page = kolega.get(URL).content.decode()
    assert "Pít víc vody." in page and "Upravit nebo smazat" not in page
    for akce in ("ulozit", "smazat"):
        odpoved = kolega.post(URL, {"akce": akce, "text_pk": text.pk, "text": "Jiný"}, follow=True)
        assert "Text mění ten, kdo ho uložil" in odpoved.content.decode()
    text.refresh_from_db()
    assert text.text == "Pít víc vody."
    s.client.post(URL, {"akce": "ulozit", "text_pk": text.pk, "text": "Pít dva litry denně.",
                        "nadpis": "doporučení nadpis nemá"})
    text.refresh_from_db()
    assert (text.text, text.title) == ("Pít dva litry denně.", "")
    s.client.post(URL, {"akce": "ulozit", "text_pk": text.pk, "text": " "})
    text.refresh_from_db()
    assert text.text == "Pít dva litry denně."
    spravce.post(URL, {"akce": "smazat", "text_pk": text.pk})
    assert not SavedText.objects.exists()
    s.report.refresh_from_db()
    assert s.report.custom_note == "Pít víc vody."                       # zpráva zůstala


def test_novy_text_z_prehledu_a_nepovedeny_zustane_napsany(lab, s):  # noqa: F811
    s.client.post(URL, {"akce": "novy", "druh": "text", "nadpis": " Spánek ", "text": "Osm hodin."})
    assert _texty() == [("text", "Spánek", "Osm hodin.")]
    page = s.client.post(URL, {"akce": "novy", "druh": "rada", "nadpis": "", "text": "y" * 2001})
    assert page.status_code == 200 and "y" * 2001 in page.content.decode()
    assert SavedText.objects.count() == 1


def test_kdo_zpravy_nepripravuje_texty_jen_cte(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    vyzkumnik = _kolega(lab, "v", Role.RESEARCHER)
    page = vyzkumnik.get(URL).content.decode()
    assert "Pít víc vody." in page and "Přidat text" not in page
    assert vyzkumnik.post(URL, {"akce": "novy", "druh": "rada", "text": "Nic."}).status_code == 403
    detail = vyzkumnik.get(reverse("report_detail", args=[s.report.pk])).content.decode()
    assert "Uložit pro další zprávy" not in detail


def test_jine_pracoviste_texty_nevidi(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    jinde = User.objects.create(username="jinde", role=Role.ADMIN, organization=Organization.objects
                                .create(name="Jiné", short_name="jine"))
    assert "Pít víc vody." not in _client(jinde).get(URL).content.decode()
    pk = SavedText.objects.get().pk
    assert _client(jinde).post(URL, {"akce": "smazat", "text_pk": pk}).status_code == 404


def test_smazany_ucet_texty_kolegum_necha(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    SavedText.objects.update(author=_kolega(lab).user)
    User.objects.get(username="kolega").delete()
    assert SavedText.objects.get().author is None
    assert "Bez autora" in s.client.get(URL).content.decode()
    assert saved_texts.offer(lab["user"], "rada")[0][0] == "Od kolegů"


# --- další druhy zpráv a přenos ------------------------------------------------------------------

def test_souhrn_za_obdobi_nabizi_totez(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    for den in (date(2024, 1, 10), date(2024, 3, 1)):
        mereni(lab, den, [38.0, 39.0])
    souhrn = period.build_draft(lab["subject"], date_from=date(2024, 1, 1),
                                date_to=date(2024, 6, 30), user=lab["user"])
    page = s.client.get(reverse("report_detail", args=[souhrn.pk])).content.decode()
    assert 'data-text="Pít víc vody."' in page
    Stranka(s.client, souhrn).uprav("ulozit-text", druh="rada", text="V zimě přidat sílu.")
    assert SavedText.objects.count() == 2


def test_slovo_z_laboratore_ma_svoje_texty(lab):  # noqa: F811
    zprava = Report(organization=lab["org"], subject=lab["subject"], kind=Report.Kind.GENETICS)
    assert saved_texts.kind_for(zprava) == "genetika"
    saved_texts.save(lab["user"], "genetika", "Výsledek berte jako doplněk.", report=zprava)
    assert saved_texts.offer(lab["user"], "genetika") and not saved_texts.offer(lab["user"], "rada")


def test_texty_se_prenesou_do_jine_instalace(lab, s):  # noqa: F811
    s.uprav("ulozit-text", druh="text", nadpis="Spánek", text="Osm hodin.")
    s.uprav("ulozit-text", druh="rada", text="Pít víc vody.")
    data = transfer.export_catalog()
    assert "autor" not in str(data["ulozene_texty"])
    SavedText.objects.filter(kind="text").delete()
    transfer.import_catalog(data)
    transfer.import_catalog(data)
    assert sorted(_texty()) == [("rada", "", "Pít víc vody."), ("text", "Spánek", "Osm hodin.")]
    assert SavedText.objects.get(kind="rada").author == lab["user"]      # svůj zůstal svůj
    assert transfer.inventory()["uložené texty"] == 2
