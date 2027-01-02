"""
Popisy pro klienta – první otázka u výsledku (Co to číslo znamená?): věta pro klienta, pro
trenéra a jak test probíhá.

- doplní je každý metodik, kterého se týkají: s nastavením testů u produktů, za které odpovídá,
  s nastavením sportů u testů v balíčcích svých sportů; správce vše, laborant jen čte,
- návrh modelu se neuloží, dokud ho metodik nepotvrdí,
- stránka otevřená déle nepřepíše text, který mezitím uložil kolega; když totéž pole změnili
  oba, nic se nepřepíše a text zůstane v poli ke kontrole.
"""

import html
import re

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.urls import reverse

from apps.catalog import answers, result_setup
from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.core import access
from apps.core.middleware import section_rule
from apps.core.models import AuditLog, Organization, Role, User
from apps.reports import llm
from apps.subjects.models import Sport


@pytest.fixture
def lab(db, settings):
    """Florbal měří CMJ, hokej izokinetiku; spiroergometrie není v balíčku ani v produktu."""
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    hokej = Sport.objects.create(organization=org, name="Hokej", code="hokej")
    cmj = Protocol.objects.create(organization=org, code="cmj", name="CMJ",
                                  family=TestFamily.FORCE_PLATE)
    iso = Protocol.objects.create(organization=org, code="iso", name="Izokinetika",
                                  family=TestFamily.DYNAMOMETRY)
    spiro = Protocol.objects.create(organization=org, code="spiro", name="Spiroergometrie",
                                    family=TestFamily.SPIROERGOMETRY)
    vyska = MetricDef.objects.create(organization=org, code="cmj_vyska", name="Výška výskoku",
                                     family=TestFamily.FORCE_PLATE, unit="cm")
    pomer = MetricDef.objects.create(organization=org, code="ir_er_pomer", name="Poměr IR/ER",
                                     family=TestFamily.DYNAMOMETRY, unit="")
    vo2 = MetricDef.objects.create(organization=org, code="vo2max", name="VO2max",
                                   family=TestFamily.SPIROERGOMETRY, unit="ml/kg/min")
    ProtocolMetric.objects.create(protocol=cmj, metric=vyska, is_primary=True)
    ProtocolMetric.objects.create(protocol=iso, metric=pomer)
    ProtocolMetric.objects.create(protocol=spiro, metric=vo2)
    TestBattery.objects.create(organization=org, sport=florbal).items.create(protocol=cmj, order=1)
    TestBattery.objects.create(organization=org, sport=hokej).items.create(protocol=iso, order=1)
    spiro.products.clear()
    return {"org": org, "florbal": florbal, "hokej": hokej, "cmj": cmj, "iso": iso,
            "spiro": spiro, "vyska": vyska, "pomer": pomer, "vo2": vo2}


def _account(lab, username, role, sports=None, **grant):
    user = User.objects.create(username=username, organization=lab["org"], role=role,
                               is_staff=role == Role.ADMIN)
    if grant or sports is not None:
        acc = access.grant(user, configured=True, **grant)
        if sports is not None:
            acc.sports.set(sports)
        access.forget(user)
    client = Client()
    client.force_login(user)
    return user, client


def _florbal(lab):
    return _account(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                    all_sports=False, settings_sports=True, settings_tests=False)


def _url(metric):
    return answers.result_url(metric, answers.MEANING)


def _form(client, metric, **changes) -> dict:
    """Co odešle prohlížeč: všechna pole stránky, skryté otisky a změny."""
    page = client.get(_url(metric)).content.decode()
    data = {"akce": "pouzit"}
    for name, text in re.findall(r'<textarea name="([^"]+)"[^>]*>(.*?)</textarea>', page, re.S):
        data[name] = html.unescape(text)
    for name, value in re.findall(r'<input type="hidden" name="(\w+_otisk)" value="([^"]*)">', page):
        data[name] = value
    return {**data, **changes}


def _may(user, lab) -> set:
    return {code for code in ("vyska", "pomer", "vo2", "cmj", "iso", "spiro")
            if result_setup.may_edit_texts(user, lab[code])}


def test_kdo_texty_doplni(lab):
    TestKind.objects.get(code="spiro").protocols.add(lab["spiro"])
    eva, _ = _florbal(lab)                        # florbal měří CMJ, ostatní jen čte
    assert _may(eva, lab) == {"vyska", "cmj"}
    petr, _ = _account(lab, "metodik_spiro", Role.METHODOLOGIST, settings_sports=False,
                       settings_tests=True, all_families=False, families=["spiro"])
    assert _may(petr, lab) == {"vo2", "spiro"}    # test v jeho produktu, i když není v balíčku
    ida, _ = _account(lab, "metodik_oboji", Role.METHODOLOGIST, sports=[lab["hokej"]],
                      all_sports=False, settings_sports=True, settings_tests=True,
                      all_families=False, families=["spiro"])
    assert _may(ida, lab) == {"pomer", "iso", "vo2", "spiro"}
    laborant, _ = _account(lab, "laborant", Role.LAB)
    admin, _ = _account(lab, "spravce", Role.ADMIN)
    assert _may(laborant, lab) == set() and len(_may(admin, lab)) == 6


def test_metodik_sportu_ulozi_vetu_trenera_i_prubeh_testu(lab):
    _, eva = _florbal(lab)
    vyska, cmj, pomer = lab["vyska"], lab["cmj"], lab["pomer"]
    page = eva.get(_url(vyska)).content.decode()
    assert "stejná pro všechny sporty" in page and f'name="test_{cmj.pk}"' in page
    eva.post(_url(vyska), _form(eva, vyska, popis="Jak vysoko  vyskočíte.", trener="Výkon nohou.",
                                **{f"test_{cmj.pk}": "Třikrát vyskočíte z místa.",
                                   f"test_{lab['iso'].pk}": "Cizí test."}))
    for item in (vyska, cmj, lab["iso"]):
        item.refresh_from_db()
    assert (vyska.athlete_text, vyska.coach_text) == ("Jak vysoko vyskočíte.", "Výkon nohou.")
    assert cmj.athlete_text == "Třikrát vyskočíte z místa." and lab["iso"].athlete_text == ""
    assert AuditLog.objects.latest("pk").detail["otazka"] == "popis"
    # cizí výsledek jen čte a uložit ho nejde ani podvrženým formulářem
    page = eva.get(_url(pomer)).content.decode()
    assert "data-jen-cteni" in page and 'name="popis"' not in page
    eva.post(_url(pomer), {"akce": "pouzit", "popis": "Ne."})
    pomer.refresh_from_db()
    assert pomer.athlete_text == ""


def test_laborant_jen_cte(lab):
    _, laborant = _account(lab, "laborant", Role.LAB)
    assert "data-jen-cteni" in laborant.get(_url(lab["vyska"])).content.decode()
    text = laborant.post(_url(lab["vyska"]), {"akce": "pouzit", "popis": "Ne."},
                         follow=True).content.decode()
    lab["vyska"].refresh_from_db()
    assert lab["vyska"].athlete_text == "" and "Výsledek nastavuje" in text


def test_navrh_modelem_se_neulozi_dokud_ho_metodik_nepotvrdi(lab, monkeypatch):
    _, eva = _florbal(lab)
    vyska, cmj, asked = lab["vyska"], lab["cmj"], []

    def fake_chat(messages, *, model=None, temperature=None, timeout=None):
        asked.append(messages[-1]["content"])
        return llm.LLMReply(
            text='{"ukazatele": {"cmj_vyska": {"sportovec": "Jak vysoko.", "trener": "Výkon nohou."},'
                 ' "ir_er_pomer": {"sportovec": "Podstrčené.", "trener": "Podstrčené."}},'
                 ' "testy": {"cmj": {"sportovec": "Výskok z místa."}}}', model="test", seconds=1)

    assert "data-navrhnout" not in eva.get(_url(vyska)).content.decode()      # bez modelu není
    monkeypatch.setattr(llm, "blocked_reason", lambda: "")
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    page = eva.post(_url(vyska), _form(eva, vyska, akce="navrhnout")).content.decode()
    assert "cmj_vyska" in asked[0] and "ir_er_pomer" not in asked[0] and "vo2max" not in asked[0]
    assert "Jak vysoko." in page and "Výkon nohou." in page and "Výskok z místa." in page
    assert "navrhl jazykový model" in page and "Podstrčené" not in page
    vyska.refresh_from_db()
    assert vyska.athlete_text == ""
    # odmítne-li model odpovědět, stránka řekne proč a nic se neztratí
    monkeypatch.setattr(llm, "blocked_reason", lambda: "Model neběží.")
    page = eva.post(_url(vyska), _form(eva, vyska, akce="navrhnout")).content.decode()
    assert "data-navrh-chyba" in page and "Model neběží." in page
    eva.post(_url(vyska), _form(eva, vyska, popis="Jak vysoko.", trener="Výkon nohou."))
    vyska.refresh_from_db()
    cmj.refresh_from_db()
    assert vyska.coach_text == "Výkon nohou." and cmj.athlete_text == ""


def test_starsi_stranka_neprepise_text_kolegy(lab):
    _, anna = _account(lab, "spravce", Role.ADMIN)
    _, eva = _florbal(lab)
    vyska, cmj = lab["vyska"], lab["cmj"]
    vyska.athlete_text = "Původní text."
    vyska.save()
    morning = _form(anna, vyska)                         # Anna má stránku otevřenou od rána
    eva.post(_url(vyska), _form(eva, vyska, popis="Evin text."))

    # Anna uloží jen průběh testu – Evin text zůstane
    anna.post(_url(vyska), {**morning, f"test_{cmj.pk}": "Výskok z místa."})
    vyska.refresh_from_db()
    cmj.refresh_from_db()
    assert vyska.athlete_text == "Evin text." and cmj.athlete_text == "Výskok z místa."

    # Anna změní totéž pole: nepřepíše ho, svůj text má dál v poli a vidí, co platí
    page = anna.post(_url(vyska), {**morning, "popis": "Annin text."}).content.decode()
    vyska.refresh_from_db()
    assert vyska.athlete_text == "Evin text."
    assert "mezitím uložil někdo jiný" in page and "Evin text." in page
    assert re.search(r'name="popis"[^>]*>Annin text\.<', page)
    # druhé uložení z téhle stránky (už s novým otiskem) projde
    mark = re.search(r'name="popis_otisk" value="(\w+)"', page).group(1)
    anna.post(_url(vyska), {"akce": "pouzit", "popis": "Annin text.", "popis_otisk": mark})
    vyska.refresh_from_db()
    assert vyska.athlete_text == "Annin text."


def test_zapis_rozhoduje_stranka_ne_filtr_adres(lab):
    assert section_rule("/sporty/vysledky/1/", "POST") is None
    assert section_rule("/nastaveni/import/", "POST") == "settings_tests"
    assert section_rule("/nastaveni/import/", "GET") is None
    # starý odkaz na Popisy pro klienta vede k produktům
    _, admin = _account(lab, "spravce", Role.ADMIN)
    assert admin.get(reverse("client_texts")).url == reverse("products")
