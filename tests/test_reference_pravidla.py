"""
Interní reference podle pravidel: obecná pravidla pracoviště (správce) a vlastní
pravidla sportu (metodik sportu) – věková pásma, věk podle ročníku, malá skupina
(mládež se ve výchozím nastavení s dospělými nemíchá), úroveň, stáří hodnot,
minimum sportu jen vyšší; pásmo podle věku v den měření; stránka jen se sporty
z rozsahu účtu a bez čísel malých skupin; náhled, oprávnění, přenos s katalogem
a nejnižší minimum 5.
"""

import importlib
from datetime import date

from django.apps import apps as django_apps
from django.urls import reverse

from apps.analytics import reference
from apps.catalog import transfer
from apps.catalog.battery_views import sport_delete_plan
from apps.catalog.models import MetricDef, ReferenceRule
from apps.core import access
from apps.core.models import AuditLog, Organization, Role
from apps.subjects.models import Consent, Sex, Sport, Subject
from tests.test_reference import Q, _user, lab  # noqa: F401  (fixtura)
from tests.test_tym import zmer

TODAY = date(2026, 12, 6)
DAY = date(2026, 3, 1)          # den měření ve fixtuře (10 florbalistek, rok narození 2006)
SG = ReferenceRule.SmallGroup


def _member(org, sport, code, birth_year, value, *, day=DAY, consent=True, sex=Sex.FEMALE):
    subject = Subject.objects.create(organization=org, code=code, sport=sport, sex=sex,
                                     birth_year=birth_year)
    zmer(subject, day, "cmj_height", [value])
    if consent:
        Consent.objects.create(subject=subject, scope=Consent.Scope.RESEARCH,
                               granted_on=date(2026, 1, 1))
    return subject


def _cmj():
    return MetricDef.objects.get(code="cmj_height")


def _index(org, **kwargs):
    return reference.ReferenceIndex(org, today=TODAY, **kwargs)


def _restricted(user, *sports, **grants):
    acc = access.grant(user, all_sports=False, **grants)
    acc.sports.set(sports)
    access.forget(user)


def test_pasmo_podle_veku_v_den_mereni_ne_podle_dnesniho(lab):  # noqa: F811
    org, florbal, _, _ = lab
    juniors = [_member(org, florbal, f"J-{i}", 2009, 18.0 + i) for i in range(8)]  # 17 let
    later = reference.ReferenceIndex(org, today=date(2027, 6, 1))     # dnes už jim je 18
    band = later.band_for(juniors[0], _cmj(), Q, day=DAY)
    assert band.age_band == "15–17 let" and band.n == 8
    # hodnota naměřená dnes by šla do pásma dospělých
    assert later.band_for(juniors[0], _cmj(), Q).age_band == "18–23 let"


def test_mladez_se_s_dospelymi_ve_vychozim_nastaveni_nemicha(lab):  # noqa: F811
    org, florbal, _, women = lab
    org.reference_min_subjects = 5
    org.save()
    young = [_member(org, florbal, f"Y13-{i}", 2013, 15.0 + i) for i in range(3)]   # do 14 let
    young += [_member(org, florbal, f"Y16-{i}", 2010, 18.0 + i) for i in range(3)]  # 15–17 let
    older = [_member(org, florbal, f"A30-{i}", 1996, 27.0 + i) for i in range(2)]   # 24–34 let
    cmj = _cmj()
    idx = _index(org)
    assert idx.band_for(young[0], cmj, Q, day=DAY) is None             # mládež pásmo nedostane
    adults = idx.band_for(older[0], cmj, Q, day=DAY)
    assert adults.age_band == reference.ADULTS and adults.n == 11      # 9 + 2, mládež ne
    assert idx.band_for(women[0], cmj, Q, day=DAY).age_band == "18–23 let"
    # sloučená skupina je v přehledu, protože na ni třicátnice padají; mládežnická žádná
    assert [(r["age_band"], r["n"], r["ok"]) for r in idx.overview({florbal.pk})] == [
        ("do 14 let", 3, False), ("15–17 let", 3, False), ("18–23 let", 9, True),
        ("24–34 let", 2, False), (reference.ADULTS, 11, True)]

    rule = ReferenceRule.objects.create(organization=org, sport=florbal, small_group=SG.SEPARATE)
    youth = _index(org).band_for(young[0], cmj, Q, day=DAY)
    assert youth.age_band == reference.YOUTH and youth.n == 6
    assert youth.group_text == "Florbal · ženy · mládež do 18 let"
    rule.small_group = SG.ALL
    rule.save()
    assert _index(org).band_for(young[0], cmj, Q, day=DAY).n == 17      # všichni dohromady
    rule.small_group = SG.NONE
    rule.save()
    idx = _index(org)
    assert idx.band_for(older[0], cmj, Q, day=DAY) is None
    assert idx.band_for(women[0], cmj, Q, day=DAY).age_band == "18–23 let"


def test_vlastni_pasma_sportu_a_vek_podle_rocniku(lab):  # noqa: F811
    org, florbal, _, women = lab
    rule = ReferenceRule(organization=org, sport=florbal, age_bounds=[18, 12, 16, 14, 14, 99])
    assert rule.bounds == [12, 14, 16, 18]                      # seřazené, bez opakování a 99
    assert rule.bands_text == "do 11 let · 12–13 let · 14–15 let · 16–17 let · 18 a více let"
    assert not rule.mixes_youth and ReferenceRule(age_bounds=[15, 20]).mixes_youth
    assert ReferenceRule(age_bounds=[]).bands_text == "bez rozlišení věku"
    # narozena v listopadu 2009: v březnu 2026 přesně 16 let, podle ročníku 17
    subject = Subject(organization=org, code="X", sport=florbal, sex=Sex.FEMALE, birth_year=2009)
    subject._birth_date = date(2009, 11, 30)
    assert ReferenceRule(age_mode="vek").age_of(subject, DAY) == 16
    assert ReferenceRule(age_mode="rocnik").age_of(subject, DAY) == 17

    rule.save()
    idx = _index(org)
    # sloučená skupina „dospělí“ by měla tytéž sportovkyně jako pásmo 18+ – nepočítá se dvakrát
    assert [r["age_band"] for r in idx.overview({florbal.pk})] == ["18 a více let"]
    band = idx.band_for(women[0], _cmj(), Q, day=DAY)
    assert band.age_band == "18 a více let" and band.n == 9
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    assert idx.rule_for(tenis.pk).bounds == [15, 18, 24, 35]    # jiný sport: obecná pravidla


def test_uroven_stari_hodnot_minimum_a_vypnuti_sportu(lab):  # noqa: F811
    org, florbal, _, women = lab
    org.reference_min_subjects = 5
    org.save()
    for subject in women[:5]:
        subject.level = Subject.Level.NATIONAL
        subject.save()
    rule = ReferenceRule.objects.create(organization=org, sport=florbal, by_level=True)
    idx = _index(org)
    national = idx.band_for(women[0], _cmj(), Q, day=DAY)
    assert national.n == 5 and national.group_text == "Florbal · ženy · národní úroveň · 18–23 let"
    assert idx.band_for(women[6], _cmj(), Q, day=DAY) is None   # trénované: 4 se souhlasem
    assert any(r["level"] == "národní úroveň" for r in idx.overview({florbal.pk}))

    rule.by_level, rule.max_years = False, 3
    rule.save()
    old = _member(org, florbal, "OLD-1", 2000, 40.0, day=date(2020, 5, 1))
    idx = _index(org)
    assert idx.band_for(women[0], _cmj(), Q, day=DAY).n == 9     # stará hodnota nevstupuje
    assert idx.band_for(old, _cmj(), Q, day=date(2020, 5, 1)) is None   # ani se nesrovnává
    rule.max_years = None
    rule.save()
    assert _index(org).band_for(women[0], _cmj(), Q, day=DAY).n == 10

    rule.min_subjects = 11
    rule.save()
    idx = _index(org)
    assert idx.min_for(florbal.pk) == 11 and idx.band_for(women[0], _cmj(), Q, day=DAY) is None
    rule.min_subjects = 6
    rule.save()
    org.reference_min_subjects = 12
    org.save()
    assert _index(org).min_for(florbal.pk) == 12                  # minimum pracoviště vyhraje
    org.reference_min_subjects = 3
    org.save()
    assert _index(org).min_for(None) == reference.MIN_SUBJECTS_FLOOR == 5

    rule.enabled = False
    rule.save()
    idx = _index(org)
    assert idx.band_for(women[0], _cmj(), Q, day=DAY) is None
    assert not idx.overview({florbal.pk})


def test_stranka_jen_sporty_z_rozsahu_a_male_skupiny_bez_cisel(lab):  # noqa: F811
    org, florbal, _, _ = lab
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    for i, value in enumerate([31.0, 37.0]):
        _member(org, tenis, f"T-{i}", 1980, value)
    user, client = _user(org, Role.LAB, "lab_florbal")
    _restricted(user, florbal)
    html = client.get(reverse("reference_settings")).content.decode()
    assert "Florbal" in html and "Tenis" not in html
    _, admin = _user(org, Role.ADMIN, "spravce")
    html = admin.get(reverse("reference_settings")).content.decode()
    assert "Tenis" in html and "málo sportovců" in html and "čísla až od 8 sportovců" in html
    # z P25 a P75 dvou sportovkyň (32,5 a 35,5) by šly dopočítat obě hodnoty
    assert "32,5" not in html and "35,5" not in html


def test_metodik_nastavuje_jen_pravidla_sveho_sportu(lab):  # noqa: F811
    org, florbal, _, _ = lab
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    eva, client = _user(org, Role.METHODOLOGIST, "metodik_florbal")
    eva.first_name, eva.last_name = "Eva", "Metodická"
    eva.save()
    _restricted(eva, florbal, settings_sports=True)
    url = reverse("reference_settings")
    page = client.get(url).content.decode()
    assert "Pravidla skupin – Florbal" in page and 'name="hranice"' in page
    assert "obecná pravidla pracoviště" in page and 'name="minimum"' not in page
    form = {"akce": "ulozit", "pro": florbal.pk, "hranice": "10, 12, 14, 16, 18", "vek": "rocnik",
            "mala": "zvlast", "uroven": "on", "stari": "4", "minimum_sportu": "9",
            "zapnuto_sport": "on"}
    assert client.post(url, form).status_code == 302
    rule = ReferenceRule.objects.get(sport=florbal)
    assert (rule.bounds, rule.age_mode, rule.small_group, rule.by_level, rule.max_years,
            rule.min_subjects, rule.enabled) == ([10, 12, 14, 16, 18], "rocnik", "zvlast", True,
                                                 4, 9, True)
    assert rule.changed_by == eva and rule.changed_by_name == "Eva Metodická"
    page = client.get(url).content.decode()
    assert "vlastní pravidla sportu" in page and "Eva Metodická" in page

    # cizí sport ne: neznámé „pro“ znamená zase její sport
    client.post(url, {**form, "pro": tenis.pk})
    assert not ReferenceRule.objects.filter(sport=tenis).exists()
    # pracoviště ne
    assert client.post(url, {"akce": "pracoviste", "zdroj": "vsichni"}).status_code == 403
    # minimum sportu pod minimem pracoviště: chyba, nic se nezmění
    page = client.post(url, {**form, "minimum_sportu": "6"}).content.decode()
    assert "smí být jen vyšší než minimum pracoviště (8)" in page
    assert ReferenceRule.objects.get(sport=florbal).min_subjects == 9
    # zpět na obecná pravidla
    assert client.post(url, {"akce": "obecna", "pro": florbal.pk}).status_code == 302
    assert not ReferenceRule.objects.filter(sport=florbal).exists()
    # založení, uložení znovu (požadavek s cizím sportem šel na její sport), smazání
    assert list(AuditLog.objects.filter(object_type="ReferenceRule").order_by("pk")
                .values_list("action", flat=True)) == ["create", "update", "delete"]

    # metodik se všemi sporty: pravidla sportů ano, obecná pravidla ne
    everyone, other = _user(org, Role.METHODOLOGIST, "metodik_vse")
    access.grant(everyone, settings_sports=True)
    assert other.post(url, {**form, "pro": ""}).status_code == 403
    assert other.post(url, {**form, "pro": tenis.pk}).status_code == 302
    assert ReferenceRule.objects.filter(sport=tenis).exists()
    # laborant bez nastavení sportů nezapisuje nic
    _, lab_client = _user(org, Role.LAB, "laborant")
    assert lab_client.post(url, {**form}).status_code == 403


def test_nahled_bez_ulozeni_chyby_a_obecna_pravidla_spravce(lab):  # noqa: F811
    org, florbal, _, women = lab
    _, admin = _user(org, Role.ADMIN, "spravce")
    url = reverse("reference_settings")
    response = admin.post(url, {"akce": "nahled", "pro": florbal.pk, "hranice": "12, 14, 16, 18",
                                "mala": "dospeli", "vek": "vek"})
    html = response.content.decode()
    assert response.status_code == 200 and "Náhled – zatím neuloženo" in html
    assert "18 a více let" in html and "18–23 let" not in html
    assert not ReferenceRule.objects.exists()

    html = admin.post(url, {"akce": "ulozit", "pro": florbal.pk,
                            "hranice": "12, x, 120"}).content.decode()
    assert "„x“ není celé číslo" in html and "120 je mimo rozsah" in html
    assert not ReferenceRule.objects.exists()

    # obecná pravidla (bez sportu) nastavuje správce; platí pro sporty bez vlastních
    assert admin.post(url, {"akce": "ulozit", "hranice": "", "mala": "vsechny",
                            "vek": "vek"}).status_code == 302
    general = ReferenceRule.objects.get(sport=None)
    assert general.bounds == [] and general.small_group == "vsechny" and general.enabled
    band = _index(org).band_for(women[0], _cmj(), Q, day=DAY)
    assert band.age_band == "bez rozlišení věku" and band.n == 9


def test_pravidla_se_prenaseji_s_katalogem_a_minimum_nejmene_5(lab):  # noqa: F811
    org, florbal, _, _ = lab
    ReferenceRule.objects.create(organization=org, small_group=SG.SEPARATE, max_years=5)
    ReferenceRule.objects.create(organization=org, sport=florbal, age_bounds=[12, 14, 16, 18],
                                 age_mode="rocnik", by_level=True, min_subjects=10,
                                 changed_by_name="Eva Metodická")
    data = transfer.export_catalog()
    items = data["interni_reference"]
    assert {(i["sport"] or {}).get("code") for i in items} == {None, "florbal"}
    sport_item = next(i for i in items if i["sport"])
    assert sport_item["age_bounds"] == [12, 14, 16, 18] and "changed_by" not in sport_item
    assert sport_item["changed_by_name"] == "Eva Metodická"

    # druhá instance: pravidla tam nejsou a balíček je starší – minimum pod 5
    ReferenceRule.objects.all().delete()
    sport_item["min_subjects"] = 3
    data["pracoviste"][0]["reference_min_subjects"] = 3
    counts = transfer.import_catalog(data)
    assert counts["pravidla interních referencí"]["nove"] == 2
    org.refresh_from_db()
    assert org.reference_min_subjects == 5
    general = ReferenceRule.objects.get(sport=None)
    assert (general.small_group, general.max_years) == ("zvlast", 5)
    rule = ReferenceRule.objects.get(sport=florbal)
    assert (rule.bounds, rule.age_mode, rule.by_level, rule.min_subjects) == (
        [12, 14, 16, 18], "rocnik", True, 5)
    again = transfer.import_catalog(data)
    assert again["pravidla interních referencí"]["beze_zmeny"] == 2


def test_migrace_zvedne_minimum_pracoviste_na_5(db):
    module = importlib.import_module("apps.catalog.migrations.0022_interni_reference_pravidla")
    low = Organization.objects.create(name="X", short_name="x", reference_min_subjects=3)
    high = Organization.objects.create(name="Y", short_name="y", reference_min_subjects=12)
    module.zvednout_minimum(django_apps, None)
    low.refresh_from_db()
    high.refresh_from_db()
    assert (low.reference_min_subjects, high.reference_min_subjects) == (5, 12)


def test_smazani_sportu_smaze_i_jeho_pravidla(lab):  # noqa: F811
    org, _, _, _ = lab
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    ReferenceRule.objects.create(organization=org, sport=tenis)
    plan = sport_delete_plan(tenis)
    assert plan["counts"]["interni_reference"] == 1
    assert any("interních referencí" in line for line in plan["removed"])
    tenis.delete()
    assert not ReferenceRule.objects.filter(organization=org).exists()
