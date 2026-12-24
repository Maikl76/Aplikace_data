"""
Popisy pro klienta – odkud se berou řádky, kdo popis doplní a jak se ukládá:

- řádky vznikají samy z katalogu: ukazatel testu, který pracoviště měří (v produktu nebo
  v baterii), je v první tabulce, ostatní v Ostatních ukazatelích katalogu,
- popis doplní každý metodik, kterého se týká: s nastavením testů u druhů testů,
  za které odpovídá, s nastavením sportů u testů v bateriích svých sportů;
  správce vše, laborant jen čte,
- návrh modelem jen pro řádky, které účet smí upravit,
- uloží se jen to, co uživatel na stránce změnil – stránka otevřená déle
  nepřepíše popis, který mezitím uložil kolega; když totéž pole změnili oba,
  nic se nepřepíše a uživatel dostane svou verzi zpátky ve zprávě.
"""

import html
import re

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.urls import reverse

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
    """Florbal měří CMJ, hokej izokinetiku; spiroergometrie není v baterii ani v produktu."""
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


def _browser_form(page: str, **changes) -> dict:
    """Co odešle prohlížeč: všechna pole (i jen ke čtení) a skryté otisky, plus změny."""
    data = {"akce": "ulozit"}
    for name, text in re.findall(r'<textarea name="([^"]+)"[^>]*>(.*?)</textarea>', page, re.S):
        data[name] = html.unescape(text)
    for name, value in re.findall(r'<input type="hidden" name="([^"]+_otisk)" value="([^"]*)">',
                                  page):
        data[name] = value
    data.update(changes)
    return data


def _editable(page: str) -> set:
    """Pole, která stránka nabízí k úpravě (mají otisk)."""
    return set(re.findall(r'name="([spt]_\d+)_otisk"', page))


def test_radky_vznikaji_samy_z_katalogu(lab):
    admin, client = _account(lab, "spravce", Role.ADMIN)
    url = reverse("client_texts")
    page = client.get(url)
    assert [r["metric"].code for r in page.context["rows"]] == ["cmj_vyska", "ir_er_pomer"]
    assert [r["metric"].code for r in page.context["others"]] == ["vo2max"]
    assert [p.code for p in page.context["protocols"]] == ["cmj", "iso"]
    assert "Řádky přibývají samy." in page.content.decode()
    # nový ukazatel u testu v baterii je hned v první tabulce, u testu mimo baterie v ostatních
    rsi = MetricDef.objects.create(organization=lab["org"], code="cmj_rsi", name="RSI",
                                   family=TestFamily.FORCE_PLATE, unit="")
    ProtocolMetric.objects.create(protocol=lab["cmj"], metric=rsi)
    vt = MetricDef.objects.create(organization=lab["org"], code="vt1", name="VT1",
                                  family=TestFamily.SPIROERGOMETRY, unit="")
    ProtocolMetric.objects.create(protocol=lab["spiro"], metric=vt)
    page = client.get(url)
    assert "cmj_rsi" in [r["metric"].code for r in page.context["rows"]]
    assert "vt1" in [r["metric"].code for r in page.context["others"]]
    # test se v části Jak testy probíhají objeví, až je v baterii – nebo v produktu
    TestBattery.objects.get(sport=lab["florbal"]).items.create(protocol=lab["spiro"], order=2)
    page = client.get(url)
    assert [p.code for p in page.context["protocols"]] == ["cmj", "iso", "spiro"]
    assert "vo2max" in [r["metric"].code for r in page.context["rows"]]
    TestBattery.objects.get(sport=lab["florbal"]).items.filter(protocol=lab["spiro"]).delete()
    assert "spiro" not in [p.code for p in client.get(url).context["protocols"]]
    TestKind.objects.get(code="spiro").protocols.add(lab["spiro"])
    assert "spiro" in [p.code for p in client.get(url).context["protocols"]]


def test_metodik_sportu_doplni_popisy_testu_v_bateriich_svych_sportu(lab):
    _, eva = _account(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                      all_sports=False, settings_sports=True, settings_tests=False)
    url = reverse("client_texts")
    vyska, pomer, vo2, cmj = lab["vyska"], lab["pomer"], lab["vo2"], lab["cmj"]
    response = eva.get(url)
    page = response.content.decode()
    # florbal měří CMJ: výška výskoku a průběh CMJ jsou její; hokej a spiro jen čte
    assert _editable(page) == {f"s_{vyska.pk}", f"t_{vyska.pk}", f"p_{cmj.pk}"}
    assert "jen čtení" in page and "Uložit popisy" in page
    assert "Upravit můžete 1 ukazatel a 1 test – ty z baterií svých sportů. Ostatní jen čtete." in page
    assert "Popis je jeden pro všechny sporty" in page

    data = _browser_form(page, **{f"s_{vyska.pk}": "Jak vysoko vyskočíte.",
                                  f"p_{cmj.pk}": "Třikrát vyskočíte z místa.",
                                  f"s_{pomer.pk}": "Cizí ukazatel.", f"s_{vo2.pk}": "Taky cizí."})
    text = eva.post(url, data, follow=True).content.decode()
    for item in (vyska, pomer, vo2, cmj):
        item.refresh_from_db()
    assert vyska.athlete_text == "Jak vysoko vyskočíte." and cmj.athlete_text == "Třikrát vyskočíte z místa."
    assert pomer.athlete_text == "" and vo2.athlete_text == "" and "2 popisy změněny" in text
    log = AuditLog.objects.filter(detail__nastaveni="popisy").latest("pk")
    assert (log.detail["ukazatele"], log.detail["testy"], log.detail["zmeneno"]) == (
        ["cmj_vyska"], ["cmj"], 2)


def test_metodik_druhu_testu_doplni_popisy_svych_druhu(lab):
    TestKind.objects.get(code="spiro").protocols.add(lab["spiro"])
    _, petr = _account(lab, "metodik_spiro", Role.METHODOLOGIST, settings_sports=False,
                       settings_tests=True, all_families=False, families=["spiro"])
    url = reverse("client_texts")
    vyska, vo2 = lab["vyska"], lab["vo2"]
    page = petr.get(url).content.decode()
    # spiroergometrie není v baterii, přesto VO2max a průběh testu (jeho produkt) upraví
    assert _editable(page) == {f"s_{vo2.pk}", f"t_{vo2.pk}", f"p_{lab['spiro'].pk}"}
    assert "z produktů, za které odpovídáte" in page
    petr.post(url, _browser_form(page, **{f"s_{vo2.pk}": "Kolik kyslíku tělo zvládne.",
                                          f"s_{vyska.pk}": "Ne jeho."}))
    vo2.refresh_from_db()
    vyska.refresh_from_db()
    assert vo2.athlete_text == "Kolik kyslíku tělo zvládne." and vyska.athlete_text == ""


def test_metodik_s_obojim_upravi_sjednoceni(lab):
    _, ida = _account(lab, "metodik_oboji", Role.METHODOLOGIST, sports=[lab["hokej"]],
                      all_sports=False, settings_sports=True, settings_tests=True,
                      all_families=False, families=["spiro"])
    TestKind.objects.get(code="spiro").protocols.add(lab["spiro"])
    page = ida.get(reverse("client_texts")).content.decode()
    pomer, vo2, iso = lab["pomer"], lab["vo2"], lab["iso"]
    assert _editable(page) == {f"s_{pomer.pk}", f"t_{pomer.pk}", f"p_{iso.pk}",
                               f"s_{vo2.pk}", f"t_{vo2.pk}", f"p_{lab['spiro'].pk}"}
    assert "ty z baterií svých sportů a z produktů, za které odpovídáte" in page


def test_laborant_jen_cte_spravce_upravi_vse(lab):
    _, laborant = _account(lab, "laborant", Role.LAB)
    url = reverse("client_texts")
    page = laborant.get(url).content.decode()
    assert not _editable(page) and "Uložit popisy" not in page and "jen čtení" not in page
    assert "Popisy doplňuje správce nebo metodik" in page
    response = laborant.post(url, {"akce": "ulozit", f"s_{lab['vyska'].pk}": "Ne."})
    assert response.status_code == 403
    assert "Popisy pro klienta doplňuje správce nebo metodik" in response.content.decode()
    lab["vyska"].refresh_from_db()
    assert lab["vyska"].athlete_text == ""

    _, admin = _account(lab, "spravce", Role.ADMIN)
    page = admin.get(url).content.decode()
    assert len(_editable(page)) == 2 * 3 + 2 and "jen čtení" not in page
    assert "Upravit můžete" not in page and "Popis je jeden pro všechny sporty" in page


def test_navrh_modelem_jen_pro_radky_ktere_ucet_upravi(lab, monkeypatch):
    _, eva = _account(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                      all_sports=False, settings_sports=True, settings_tests=False)
    url = reverse("client_texts")
    asked = []

    def fake_chat(messages, *, model=None, temperature=None, timeout=None):
        asked.append(messages[-1]["content"])
        return llm.LLMReply(
            text='{"ukazatele": {"cmj_vyska": {"sportovec": "Jak vysoko.", "trener": "Výkon nohou."},'
                 ' "ir_er_pomer": {"sportovec": "Podstrčené.", "trener": "Podstrčené."}},'
                 ' "testy": {"cmj": {"sportovec": "Výskok z místa."}}}', model="test", seconds=1)

    monkeypatch.setattr(llm, "blocked_reason", lambda: "")
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    page = eva.post(url, {"akce": "navrhnout"})
    text = page.content.decode()
    assert "cmj_vyska" in asked[0] and "ir_er_pomer" not in asked[0] and "vo2max" not in asked[0]
    rows = {r["metric"].code: r for r in page.context["rows"] + page.context["others"]}
    assert rows["cmj_vyska"]["text_s"] == "Jak vysoko." and rows["cmj_vyska"]["draft"]
    # co model vrátil navíc, se na cizí řádek nedostane
    assert rows["ir_er_pomer"]["text_s"] == "" and not rows["ir_er_pomer"]["draft"]
    assert "Výskok z místa." in text and "Podstrčené." not in text
    # uložení návrhu (prohlížeč pošle předvyplněné texty)
    eva.post(url, _browser_form(text))
    lab["vyska"].refresh_from_db()
    lab["cmj"].refresh_from_db()
    assert lab["vyska"].coach_text == "Výkon nohou." and lab["cmj"].athlete_text == "Výskok z místa."
    # její řádky jsou hotové – cizí bez popisu ji nezdrží
    text = eva.post(url, {"akce": "navrhnout"}, follow=True).content.decode()
    assert "které upravujete, už popis mají" in text and len(asked) == 1


def test_starsi_stranka_neprepise_popis_kolegy(lab):
    _, anna = _account(lab, "spravce", Role.ADMIN)
    _, eva = _account(lab, "metodik_florbal", Role.METHODOLOGIST, sports=[lab["florbal"]],
                      all_sports=False, settings_sports=True, settings_tests=False)
    url = reverse("client_texts")
    vyska, pomer = lab["vyska"], lab["pomer"]
    vyska.athlete_text = "Původní text."
    vyska.save()
    morning = anna.get(url).content.decode()            # Anna má stránku otevřenou od rána

    # Eva mezitím popis výšky výskoku upraví
    eva.post(url, _browser_form(eva.get(url).content.decode(),
                                **{f"s_{vyska.pk}": "Evin text."}))
    vyska.refresh_from_db()
    assert vyska.athlete_text == "Evin text."

    # Anna uloží jiný řádek – Evin text zůstane
    text = anna.post(url, _browser_form(morning, **{f"s_{pomer.pk}": "Poměr sil rotátorů."}),
                     follow=True).content.decode()
    vyska.refresh_from_db()
    pomer.refresh_from_db()
    assert vyska.athlete_text == "Evin text." and pomer.athlete_text == "Poměr sil rotátorů."
    assert "1 popis změněn" in text and "mezitím uložil" not in text

    # Anna změní totéž pole – nepřepíše ho a svou verzi dostane zpátky
    text = anna.post(url, _browser_form(morning, **{f"s_{vyska.pk}": "Annin text."}),
                     follow=True).content.decode()
    vyska.refresh_from_db()
    assert vyska.athlete_text == "Evin text."
    assert "Tento popis mezitím uložil někdo jiný" in text and "Uloženo" not in text
    assert "Výška výskoku (pro sportovce): „Annin text.“" in text
    assert AuditLog.objects.filter(detail__nastaveni="popisy").latest("pk").detail["konflikty"] == 1

    # po načtení aktuální stránky už změna projde
    fresh = anna.get(url).content.decode()
    anna.post(url, _browser_form(fresh, **{f"s_{vyska.pk}": "Annin text."}))
    vyska.refresh_from_db()
    assert vyska.athlete_text == "Annin text."


def test_zapis_rozhoduje_stranka_ne_filtr_adres(lab):
    assert section_rule("/nastaveni/popisy/", "POST") is None
    assert section_rule("/nastaveni/import/", "POST") == "settings_tests"
    assert section_rule("/nastaveni/import/", "GET") is None
