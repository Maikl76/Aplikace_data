"""
Asistentka (12/2026): poradí, co teď (kroky napříč aplikací s větou proč), ukáže kde
(zvýraznění místa, průvodci přes stránky) a odpovídá na dotazy k aplikaci z nápovědy.

Hlídá se hlavně to, co bylo rozhodnuto: jen pro laboratoř; asistentka sama nic nemění;
jazykový model dostane otázku, pasáže nápovědy, roli, stránku a názvy nehotových kroků –
nic o klientech ani o tazateli; odkázat smí jen na stránky, na které účet smí; dotaz
se ukládá bez účtu a odpověď si vyzvedne jen prohlížeč, který se ptal.
"""

import json
import re
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.assistant import answer, knowledge, targets, todo, tours
from apps.assistant.models import AssistantQuestion
from apps.core import access, attention
from apps.core.middleware import section_rule
from apps.core.models import Organization, Role, User
from apps.evidence.models import Article
from apps.genetics import clients
from apps.genetics.models import GeneCard
from apps.genetics.seed import seed_domains
from apps.measurements.models import TestSession
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.rules.models import Rule, Severity
from apps.subjects.models import Subject, SubjectIdentity
from tests.test_genetika import _card, _variant
from tests.test_llm import model  # noqa: F401  (fixtura: model na místním serveru)
from tests.test_novy_sportovec import form as subject_form
from tests.test_pruvodci_den_zprava import _measure, den  # noqa: F401  (fixtura: testovací den)

OTAZKA = "Jak založím účet kolegovi?"


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.LLM_ENABLED = False
    call_command("seed_roles", verbosity=0)
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _user(org, role, username, **grants):
    user = User.objects.create(username=username, organization=org, role=role,
                               first_name="Xaverie", last_name="Nepovědělová")
    if grants:
        access.grant(user, **grants)
    client = Client()
    client.force_login(user)
    return user, client


def _ask(client, text=OTAZKA, page="/nastaveni/"):
    return client.post(reverse("assistant_ask"), {"otazka": text, "stranka": page})


# --- co teď ----------------------------------------------------------------------------

def test_kazdy_krok_ma_vetu_proc(org):
    """Krok bez věty „proč“ by asistentka ukázala holý – nový krok musí větu dostat."""
    admin, _ = _user(org, Role.ADMIN, "spravce")
    metodik, _ = _user(org, Role.METHODOLOGIST, "metodik")
    keys = {s.key for s in todo.SECTIONS}
    assert {section for section, _ in todo.WHY} <= keys
    seen = 0
    for user in (admin, metodik):
        for section in todo.sections_for(user):
            for step in section.steps(user):
                assert step.get("why") or todo.why(section.key, step["title"]), (
                    section.key, step["title"])
                seen += 1
    assert seen > 15


def test_co_ted_podle_role(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    data = todo.overview(admin)
    groups = {g["key"]: g for g in data["groups"]}
    # správce: totéž, co mu ukáže Přehled, a metodika, dokud ji nikdo jiný nemá na starosti
    items = groups["spravce"]["required"]
    assert items and all(i["why"] and i["url"] and not i["blocked"] for i in items)
    assert [i["title"] for i in items] == [
        i.title for i in attention.items(admin) if i.key != "produkty"]
    assert "Zatím jste tu jen vy" in {i["title"] for i in items}
    assert [i["title"] for i in groups["metodika"]["required"]] == ["Produkty"]
    assert set(groups) <= {"dnes", "spravce", "metodika", "genetika"} and "genetika" in groups
    assert data["pending"] == sum(len(g["required"]) for g in data["groups"])
    assert not data["read_only"]

    laborant, _ = _user(org, Role.LAB, "laborant")
    lab_groups = [g["key"] for g in todo.overview(laborant)["groups"]]
    assert lab_groups == ["dnes"]

    metodik, _ = _user(org, Role.METHODOLOGIST, "metodik")
    met = {g["key"]: g for g in todo.overview(metodik)["groups"]}
    # metodik: jeden další krok u svých produktů a články; co čeká na správce, nevidí
    assert "metodika" in met and "spravce" not in met
    assert [i["title"] for i in met["metodika"]["required"]] == ["Produkty"]
    assert met["metodika"]["required"][0]["url"].startswith("/sporty/produkty/")

    vyzkumnik, _ = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert todo.overview(vyzkumnik)["read_only"]
    trener, _ = _user(org, Role.COACH, "trener")
    assert todo.sections_for(trener) == [] and tours.for_user(trener) == []
    assert targets.for_user(trener) == {}


def test_garantovi_ukaze_co_ceka_na_schvaleni(org):
    garant, client = _user(org, Role.LAB, "garant")
    variant = _variant(org)
    card = _card(variant, status=GeneCard.Status.REVIEW)
    assert todo.waiting_for(garant) == []                      # není garant – nic nečeká
    variant.domain.guarantors.add(garant)
    Rule.objects.create(code="gen", name="Genotyp a výkon", severity=Severity.LOW,
                        condition={"all": [{"genotype": variant.rsid, "in": ["CT"]},
                                           {"metric": "vo2max", "op": ">", "value": 50}]},
                        finding_template="Výsledek je uveden vedle měření.")
    # karta cizí oblasti na něj nečeká
    other = _variant(org, gene="COL5A1", rsid="rs12722", domain="pohybovy_aparat")
    _card(other, status=GeneCard.Status.REVIEW)
    waiting = todo.waiting_for(garant)
    assert [w["url"] for w in waiting if "karta" in w["title"]] == [
        reverse("genetics_review_summary", args=[card.pk])]
    assert any("Genotyp a výkon" in w["title"] and w["selector"] == "#schvaleni"
               for w in waiting)
    page = client.get(reverse("assistant_panel")).content.decode()
    assert "Čeká na vás" in page and "ACTN3" in page


# --- panel a přístup -------------------------------------------------------------------

def test_asistentka_jen_pro_laborator(org):
    for role, name in ((Role.ADMIN, "a"), (Role.LAB, "b"), (Role.METHODOLOGIST, "c"),
                       (Role.RESEARCHER, "d")):
        _, client = _user(org, role, name)
        page = client.get(reverse("assistant_panel"))
        assert page.status_code == 200, role
        text = page.content.decode()
        assert "Co teď" in text and "Zeptat se" in text and "Provedu vás" in text
        assert 'id="asistentka"' in client.get(reverse("about")).content.decode()

    for role, name in ((Role.COACH, "trener"), (Role.ATHLETE, "sportovec")):
        _, client = _user(org, role, name)
        assert client.get(reverse("assistant_panel")).status_code in (302, 403)
        assert _ask(client).status_code in (302, 403)
        home = client.get("/", follow=True).content.decode()
        assert 'id="asistentka"' not in home and "asistentka.js" not in home
    assert AssistantQuestion.objects.count() == 0
    assert Client().get(reverse("assistant_panel")).status_code == 302      # nepřihlášený


def test_stranka_ma_tlacitko_a_kroky_pro_asistentku(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    page = client.get(reverse("booking_offers")).content.decode()
    assert 'data-asist-otevrit' in page and "js/asistentka.js" in page
    assert "Program, ne člověk" in page
    # kroky stránky čte asistentka přímo ze stránky – nikam se neposílají
    assert 'data-asist-postup="' in page and "data-asist-krok" in page
    assert 'data-hotovo="0"' in page and 'data-nazev="Nabídka a ceny"' in page


def test_panel_vyzkumnika_nic_nenastavuje(org):
    _, client = _user(org, Role.RESEARCHER, "vyzkumnik")
    page = client.get(reverse("assistant_panel")).content.decode()
    assert "nic nenastavuje ani nezapisuje" in page
    assert "Pro váš účet tu žádný průvodce není." in page
    assert "Dotazy asistentce" not in page                                   # jen správce


# --- průvodci --------------------------------------------------------------------------

def test_pruvodci_podle_opravneni(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    assert [t["key"] for t in tours.for_user(admin)] == [
        "pracoviste", "produkt", "clanek", "den", "zpravy", "pravidlo", "gen", "klient", "import"]
    laborant, _ = _user(org, Role.LAB, "laborant")
    assert [t["key"] for t in tours.for_user(laborant)] == ["den", "zpravy", "import"]
    access.grant(laborant, genetics=True)                        # smí vyšetřovat genetiku
    assert [t["key"] for t in tours.for_user(laborant)] == ["den", "zpravy", "klient", "import"]
    metodik, _ = _user(org, Role.METHODOLOGIST, "metodik")
    assert [t["key"] for t in tours.for_user(metodik)] == ["produkt", "clanek", "zpravy", "pravidlo"]
    vyzkumnik, _ = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert tours.for_user(vyzkumnik) == []


def test_krok_pruvodce_rika_kde_na_co_a_co_s_tim(org):
    """Žádné „jděte někam“: každý krok má stránku, přesný prvek a druh (podívat, kliknout, vyplnit)."""
    admin, _ = _user(org, Role.ADMIN, "spravce")
    for tour in tours.for_user(admin):
        steps = tour["steps"]
        for i, step in enumerate(steps):
            assert step["action"] in (tours.LOOK, tours.CLICK, tours.FILL), step
            assert step["target"] and step["title"] and step["text"]
            # stránku krok otevře sám: pevná adresa, nebo druh záznamu, o který si řekne
            assert bool(step["url"]) != bool(step["kind"]), step
            assert re.compile(step["path"])
            if step["url"]:
                assert re.search(step["path"], step["url"].split("?")[0])
            # šipka se nesmí splést s menu: cíl je kotva (#…), nebo prvek v obsahu stránky
            for selector in filter(None, [*step["target"].split(" || "),
                                          *step["ready"].split(" || "), step["done"]]):
                assert selector.startswith(("#", "main ", "{kotva}")), (step["title"], selector)
            # tlačítko odbočky má smysl jen tam, kde odbočka hned za krokem je
            if step["offer"]:
                assert not step["side"] and steps[i + 1]["side"], step["title"]
        # průvodce začne sám: první krok je na pevné adrese a hlavní řada nezačíná odbočkou
        assert steps[tour["start"]]["url"], tour["key"]
        assert not steps[0]["side"], tour["key"]
    den_tour = next(t for t in tours.for_user(admin) if t["key"] == "den")
    main = [s for s in den_tour["steps"] if not s["side"]]
    first, second, third, fourth = main[:4]
    assert first["url"] == reverse("session_create") and first["action"] == tours.FILL
    assert first["ready"] == "main input[name=subject]"      # po výběru klienta jde dál sám
    assert second["title"] == "Vyberte testy" and second["action"] == tours.FILL
    assert third["action"] == tours.CLICK                     # zakládá uživatel, ne průvodce
    assert fourth["kind"] == "den" and fourth["url"] == ""
    assert set(tours.KINDS.values()) == set(tours.EXAMPLES)


def _den_tour(user) -> dict:
    return next(t for t in tours.for_user(user) if t["key"] == "den")


def test_pruvodce_dnem_nekonci_ve_slepe_ulicce(org):
    """
    Nové pracoviště: klient ještě není, není koho vybrat – průvodce začne jeho založením.
    Jakmile klient je, začíná výběrem a založení je odbočka z karty kroku. Účet, který
    klienta zakládat nesmí, kroky založení nedostane.
    """
    admin, _ = _user(org, Role.ADMIN, "spravce")
    # klienti jiného pracoviště se nepočítají – tohle pracoviště pořád nemá koho vybrat
    Subject.objects.create(organization=Organization.objects.create(name="Jiné", short_name="jine"),
                           code="JINE-0001")
    tour = _den_tour(admin)
    steps = tour["steps"]
    start = steps[tour["start"]]
    assert tour["start"] == 1 and start["side"] == tours.NEW_ATHLETE and "žádný klient" in tour["note"]
    assert start["url"] == reverse("subject_new") + "?zpet=mereni" and start["action"] == tours.FILL
    assert [s["title"] for s in steps if s["side"] == tours.NEW_ATHLETE] == [
        "Údaje klienta", "Založte klienta", "Nové měření"]
    # den bez testů (sport bez baterie): odbočka před krokem „Otevřete test“
    titles = [s["title"] for s in steps]
    no_tests = [s for s in steps if s["side"] == tours.NO_TESTS]
    assert [s["title"] for s in no_tests] == ["Vyberte test", "Přidejte test"]
    assert titles.index("Přidejte test") + 1 == titles.index("Otevřete test")
    assert all("[data-prvni]" in s["target"] for s in no_tests)       # jen dokud den testy nemá
    assert len([s for s in steps if not s["side"]]) == 13

    sport = Subject.objects.create(organization=org, code="FTVS-0001").sport
    assert sport is None
    tour = _den_tour(admin)
    assert tour["start"] == 0 and tour["note"] == ""
    assert tour["steps"][0]["offer"] == "Klient ještě není v aplikaci"
    assert tour["steps"][1]["side"] == tours.NEW_ATHLETE

    # laborant bez oprávnění Klienti: žádná odbočka, žádné tlačítko
    laborant, _ = _user(org, Role.LAB, "laborant", subjects_edit=False)
    tour = _den_tour(laborant)
    assert tour["start"] == 0 and tour["steps"][0]["offer"] == ""
    assert not [s for s in tour["steps"] if s["side"] == tours.NEW_ATHLETE]
    assert "sportovec" not in tours.kinds_for(laborant)
    bez_jmen, _ = _user(org, Role.LAB, "bez-jmen", names=False)      # jméno by zadat nemohl
    assert _den_tour(bez_jmen)["steps"][0]["offer"] == ""
    # … a neaktivní klient se nepočítá (ve formuláři dne se nenabízí)
    Subject.objects.filter(organization=org).update(is_active=False)
    assert _den_tour(admin)["start"] == 1


def test_formular_dne_umi_sportovce_ktery_v_aplikaci_neni(org, den):  # noqa: F811
    """
    Formulář testovacího dne nabízí založení klienta; po založení se vrátí s ním vybraným
    (průvodce pak pokračuje výběrem testů). Kdo zakládat nesmí, odkaz nevidí.
    """
    _, client = _user(org, Role.LAB, "laborant")
    link = reverse("subject_new") + "?zpet=mereni"
    page = client.get(reverse("session_create")).content.decode()
    assert page.count(f'href="{link}"') == 2 and "Založit nového klienta" in page
    assert 'id="testy-dne"' in page
    form = client.get(link).content.decode()
    assert "← Nový testovací den" in form and "klient bude" in form
    response = client.post(link, subject_form(den["sport"]))
    subject = Subject.objects.latest("pk")
    assert response.url == f"{reverse('session_create')}?klient={subject.pk}"
    back = client.get(response.url).content.decode()
    assert f'name="subject" x-ref="hodnota" value="{subject.pk}"' in back
    # bez návratu (ze seznamu klientů) vede založení na kartu klienta jako dřív
    response = client.post(reverse("subject_new"), subject_form(den["sport"], last_name="Jiná"))
    assert response.url == reverse("subject_detail", args=[Subject.objects.latest("pk").pk])
    assert "← Klienti" in client.get(reverse("subject_new")).content.decode()
    _, bez_mereni = _user(org, Role.LAB, "bez-mereni", measure=False)
    response = bez_mereni.post(link, subject_form(den["sport"], last_name="Třetí"))
    assert response.url == reverse("subject_detail", args=[Subject.objects.latest("pk").pk])
    # na kartě klienta je tlačítko, na které průvodce ukáže, když se na ni dojde jinudy
    card = client.get(response.url).content.decode()
    assert _has(card, 'main a[href*="/mereni/novy/?klient="]')

    # účet bez oprávnění Klienti: odkaz není; bez klientů stránka řekne, kdo je zakládá
    _, other = _user(org, Role.LAB, "bez-sportovcu", subjects_edit=False)
    page = other.get(reverse("session_create")).content.decode()
    assert link not in page and 'id="novy-sportovec"' not in page
    _, bez_jmen = _user(org, Role.LAB, "bez-jmen", names=False)
    assert link not in bez_jmen.get(reverse("session_create")).content.decode()
    Subject.objects.update(is_active=False)
    page = other.get(reverse("session_create")).content.decode()
    assert "zatím není žádný klient" in page and "Nastavení → Kolegové" in page and link not in page
    assert "Založit prvního klienta" in client.get(reverse("session_create")).content.decode()


def test_den_bez_testu_ma_znacku_pro_pruvodce(org, den):  # noqa: F811
    """Den bez testů: formulář Přidat test nese data-prvni – průvodce na něj ukáže; s testem už ne."""
    admin, client = _user(org, Role.ADMIN, "spravce")
    prazdny = TestSession.objects.create(organization=org, subject=den["subject"],
                                         date=timezone.localdate() - timedelta(days=3))
    steps = [s for s in _den_tour(admin)["steps"] if s["side"] == tours.NO_TESTS]
    empty = client.get(reverse("session_detail", args=[prazdny.pk])).content.decode()
    full = client.get(reverse("session_detail", args=[den["session"].pk])).content.decode()
    for step in steps:
        assert _has(empty, step["target"]) and not _has(full, step["target"]), step["title"]
        if step["ready"]:
            assert _has(empty, step["ready"]) and _has(full, step["ready"])
    assert not _has(empty, '#nahrat ul a[href*="/mereni/provedeni/"]')
    assert _has(full, '#nahrat ul a[href*="/mereni/provedeni/"]')


def test_pruvodce_importem_po_ulozeni_preskoci_kontrolu(org):
    """Jasný soubor se uloží hned: průvodce z „Vyberte soubor“ skočí rovnou na „Hotovo“."""
    laborant, client = _user(org, Role.LAB, "laborant")
    steps = next(t for t in tours.for_user(laborant) if t["key"] == "import")["steps"]
    prvni, posledni = steps[0], steps[-1]
    assert prvni["done"] == "main [data-ulozeno]" and prvni["path"] == posledni["path"]
    page = client.get(reverse("import_list")).content.decode()
    assert _has(page, prvni["target"])
    # po výběru souboru průvodce nečeká na políčko: otevřel by starší čekající soubor a tím by
    # právě běžící nahrávání přerušil
    assert prvni["ready"] == ""
    assert "data-ulozeno" not in page                    # dokud se nic neuložilo, nepřeskakuje
    assert not [s for s in steps if s["side"]]
    source = Path("static/js/asistentka.js").read_text(encoding="utf-8")
    assert "step.done && shown(step.done)" in source


def test_hlaska_aplikace_ma_znacku(org, den):  # noqa: F811
    """Chybová hláška nese data-hlaska – karta průvodce ji zopakuje (bývá nahoře mimo okno)."""
    _, client = _user(org, Role.LAB, "laborant")
    page = client.post(reverse("subject_new"), subject_form(den["sport"]), follow=True)
    assert 'data-hlaska="success"' in page.content.decode()
    _, other = _user(org, Role.LAB, "bez-sportovcu", subjects_edit=False)
    page = other.get(reverse("subject_new"), follow=True).content.decode()
    assert 'data-hlaska="error"' in page and 'role="alert"' in page


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
        "track", "wbr"}
PART = re.compile(r'''(?P<tag>^[a-z][a-z0-9]*)|\#(?P<id>[\w-]+)|\.(?P<cls>[\w-]+)'''
                  r'''|\[(?P<attr>[\w-]+)(?:(?P<op>[\^$*]?=)"?(?P<val>[^"\]]*)"?)?\]''')


class _Tree(HTMLParser):
    """Strom prvků stránky – jen tolik, kolik je potřeba na selektory z průvodců."""

    def __init__(self):
        super().__init__()
        self.nodes, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        self.nodes.append({"tag": tag, "attrs": dict(attrs),
                           "parent": self.stack[-1] if self.stack else None})
        if tag not in VOID:
            self.stack.append(len(self.nodes) - 1)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.nodes[self.stack[i]]["tag"] == tag:
                del self.stack[i:]
                break


def _fits(node, compound: str) -> bool:
    for part in PART.finditer(compound):
        attrs = node["attrs"]
        if part["tag"] and node["tag"] != part["tag"]:
            return False
        if part["id"] and attrs.get("id") != part["id"]:
            return False
        if part["cls"] and part["cls"] not in (attrs.get("class") or "").split():
            return False
        if part["attr"]:
            if part["attr"] not in attrs:
                return False
            value, wanted, op = attrs[part["attr"]] or "", part["val"], part["op"]   # holý atribut = ""
            if op and not {"=": value == wanted, "^=": value.startswith(wanted),
                           "$=": value.endswith(wanted), "*=": wanted in value}[op]:
                return False
    return True


def _has(html: str, selector: str) -> bool:
    """Je na stránce prvek podle selektoru průvodce? („a || b“ = stačí jedna z možností.)"""
    tree = _Tree()
    tree.feed(html)
    for option in selector.split(" || "):
        if "{kotva}" in option:              # závisí na adrese stránky – ověřuje prohlížeč
            continue
        *above, last = option.split()
        for node in tree.nodes:
            if not _fits(node, last):
                continue
            parent, missing = node["parent"], list(above)
            while missing and parent is not None:
                if _fits(tree.nodes[parent], missing[-1]):
                    missing.pop()
                parent = tree.nodes[parent]["parent"]
            if not missing:
                return True
    return False


def test_selektor_pro_testy():
    html = ('<main><form id="f"><table><tbody><tr><td><a class="btn x" href="/a/12/">u</a>'
            '<input name="n" type="text"></td></tr></tbody></table></form></main>')
    assert _has(html, "main table tbody tr a") and _has(html, '#f a.btn[href$="/12/"]')
    assert _has(html, "main form input[name=n]") and _has(html, 'a[href*="/a/"]')
    assert not _has(html, "main ul a") and not _has(html, "a.btn-primary")
    assert not _has(html, '#f a[href^="/b/"]') and not _has(html, "{kotva} a")
    assert _has(html, "{kotva} a || main a.btn")
    assert _has('<form id="p" data-prvni><select></select></form>', "#p[data-prvni] select")
    assert not _has('<form id="p"><select></select></form>', "#p[data-prvni] select")


def _pages(client, steps, urls):
    """Pro kroky, jejichž stránku známe, ověří, že na ní je, na co má šipka ukázat."""
    checked = 0
    for tour_key, step in steps:
        url = step["url"] or urls.get(step["path"])
        if not url:
            continue
        page = client.get(url)
        assert page.status_code == 200, (tour_key, step["title"], url)
        html = page.content.decode()
        assert _has(html, step["target"]), (tour_key, step["title"], step["target"], url)
        if step["ready"]:
            assert _has(html, step["ready"]), (tour_key, step["title"], step["ready"])
        checked += 1
    return checked


def test_kroky_pruvodcu_maji_na_strance_sve_misto(org, den):  # noqa: F811
    """
    Každý krok průvodce: stránka se otevře a je na ní přesně ten prvek, na který má šipka
    ukázat – na pevných stránkách i na záznamech (den, zadávání, zpráva, pravidlo, karta).
    """
    admin, client = _user(org, Role.ADMIN, "spravce")
    _user(org, Role.LAB, "kolega")                                  # ať je komu nastavit přístup
    session, run = den["session"], den["run"]
    _measure(run, den["cmj_m"], 30, 31, 30.5)
    report = report_services.build_draft(session, user=admin, audience=Audience.ATHLETE)
    rule = Rule.objects.create(organization=org, code="cmj_nizko", name="Nízký výskok",
                               severity=Severity.LOW, finding_template="Výskok je nízký.",
                               condition={"metric": "cmj_m", "op": "<", "value": 20})
    gene = _variant(org)                                            # gen čeká na odpovědi garanta
    _card(gene)
    gene.domain.guarantors.add(admin)
    clients.add(admin, den["subject"])                              # první krok: souhlas
    article = Article.objects.create(title="Studie skoku", status="approved", ai_podklady={
        "spolehlivost": [{"velicina": "x", "statistika": "MDC", "hodnota": 2, "citace": "MDC 2."}]})
    urls = {
        tours.SUBJECT: reverse("subject_detail", args=[den["subject"].pk]),
        tours.SESSION: reverse("session_detail", args=[session.pk]),
        tours.RUN: reverse("run_entry", args=[run.pk]),
        tours.REPORT: reverse("report_detail", args=[report.pk]),
        tours.RULE: reverse("rule_edit", args=[rule.pk]),
        tours.GENE: tours.example(admin, "gen"),
        tours.CLIENT: tours.example(admin, "klient"),
        tours.PRODUCT: tours.example(admin, "produkt"),
        tours.RESULT: tours.example(admin, "vysledek"),
        tours.FINDINGS: reverse("article_findings", args=[article.pk]),
    }
    assert urls[tours.PRODUCT] == reverse("product_detail", args=["force_plate"])
    assert urls[tours.RESULT].startswith(reverse("result_setup", args=[den["cmj_m"].pk]) + "?otazka=popis")
    assert urls[tours.GENE] == reverse("genetics_gene", args=[gene.pk]) + "?otazka=dela"
    assert urls[tours.CLIENT].startswith(reverse("genetics_subject", args=[den["subject"].pk]))
    for path, url in urls.items():
        assert re.search(path, url.partition("?")[0]), (path, url)
    # den bez testů má vlastní test (značka data-prvni je jen na dni bez testů)
    steps = [(t["key"], s) for t in tours.for_user(admin) for s in t["steps"]
             if s["side"] != tours.NO_TESTS]
    assert len(steps) == 62
    assert _pages(client, steps, urls) == len(steps) - 3            # bez tří kroků nahraného souboru
    # příklad ze serveru vede na tytéž záznamy
    for kind, path in (("den", tours.SESSION), ("provedeni", tours.RUN), ("zprava", tours.REPORT),
                       ("pravidlo", tours.RULE), ("gen", tours.GENE), ("klient", tours.CLIENT),
                       ("sportovec", tours.SUBJECT), ("clanek", tours.FINDINGS)):
        assert tours.example(admin, kind) == urls[path], kind
    # i cíle „otevřít a ukázat“ z odpovědí a z „Co teď“
    for key, target in targets.for_user(admin).items():
        page = client.get(target["url"])
        assert page.status_code == 200, key
        if target["selector"]:
            assert _has(page.content.decode(), target["selector"]), (key, target["selector"])


def test_kroky_pruvodce_na_nahranem_souboru(db, settings):
    """Import z přístroje: na kontrole nahraného souboru jsou všechny tři otázky i Uložit."""
    from apps.ingest import services as ingest
    from tests.test_ingest import _legacy_excel

    settings.LLM_ENABLED = False
    call_command("seed_roles", verbosity=0)
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")  # noqa: F811
    admin, client = _user(org, Role.ADMIN, "spravce")
    batch = ingest.stage_file(uploaded_file=_legacy_excel(), user=admin, organization=org,
                              adapter_code="legacy_excel")
    url = reverse("import_detail", args=[batch.pk])
    assert tours.example(admin, "davka") == url and re.search(tours.BATCH, url)
    steps = [(t["key"], s) for t in tours.for_user(admin) for s in t["steps"]
             if s["path"] == tours.BATCH]
    assert _pages(client, steps, {tours.BATCH: url}) == 3


def test_priklad_zaznamu_jen_v_rozsahu_uctu(org, den):  # noqa: F811
    """Průvodce si řekne o poslední záznam, aby krok otevřel sám – dostane jen to, na co účet smí."""
    laborant, client = _user(org, Role.LAB, "laborant")
    session = den["session"]
    url = reverse("assistant_example", args=["den"])
    assert client.get(url).json() == {"url": reverse("session_detail", args=[session.pk])}
    assert client.get(reverse("assistant_example", args=["provedeni"])).json()["url"] == reverse(
        "run_entry", args=[den["run"].pk])
    # druh, který v průvodcích účtu není (laborant pravidla nenastavuje), a neznámý druh
    Rule.objects.create(organization=org, code="p", name="P", severity=Severity.LOW,
                        finding_template="x", condition={"metric": "cmj_m", "op": "<", "value": 1})
    assert client.get(reverse("assistant_example", args=["pravidlo"])).json() == {"url": ""}
    assert client.get(reverse("assistant_example", args=["neznamy"])).json() == {"url": ""}
    assert tours.kinds_for(laborant) == {"den", "provedeni", "zprava", "davka", "sportovec"}
    athlete = reverse("assistant_example", args=["sportovec"])
    assert client.get(athlete).json() == {"url": reverse("subject_detail", args=[den["subject"].pk])}
    # cizí pracoviště: jeho záznamy se neukážou, i když jsou novější
    cizi = Organization.objects.create(name="Jiné", short_name="jine")
    _, other = _user(cizi, Role.LAB, "cizi")
    assert other.get(url).json() == {"url": ""} and other.get(athlete).json() == {"url": ""}
    _, cizi_spravce = _user(cizi, Role.ADMIN, "cizi-spravce")
    assert cizi_spravce.get(reverse("assistant_example", args=["pravidlo"])).json() == {"url": ""}
    _, spravce = _user(org, Role.ADMIN, "spravce")
    assert spravce.get(reverse("assistant_example", args=["pravidlo"])).json()["url"] == reverse(
        "rule_edit", args=[Rule.objects.get(code="p").pk])
    # výzkumník průvodce nemá, portál se k asistentce nedostane
    _, researcher = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert researcher.get(url).json() == {"url": ""}
    _, coach = _user(org, Role.COACH, "trener")
    assert coach.get(url).status_code in (302, 403)


def test_definice_pruvodcu_neobsahuji_data(org, den):  # noqa: F811
    """Do prohlížeče jdou jen kroky – žádný kód ani jméno klienta, žádná adresa záznamu."""
    _, client = _user(org, Role.ADMIN, "spravce")
    page = client.get(reverse("assistant_panel")).content.decode()
    assert "Stránky otevírám sama" in page and den["subject"].code not in page
    data = re.search(r'<script id="asist-pruvodci-data"[^>]*>(.*?)</script>', page, re.S).group(1)
    sent = json.loads(data)
    assert [s["title"] for s in sent["den"]["steps"]][:2] == ["Vyberte klienta",
                                                             "Údaje klienta"]
    assert sent["den"]["start"] == 0 and sent["den"]["note"] == ""
    assert reverse("session_detail", args=[den["session"].pk]) not in data
    assert not re.search(r"/(mereni|zpravy|import|sportovci)/\d+/", data)   # záznamy jen na vyžádání
    assert 'data-priklad="/asistentka/priklad/DRUH/"' in client.get(reverse("about")).content.decode()


# --- nápověda: index a hledání ---------------------------------------------------------

def test_index_napovedy(org):
    index = knowledge.index()
    docs = {p.doc for p in index.passages}
    assert {"pravidla.md", "pristupy.md", "o-aplikaci", "genetika-navod"} <= docs
    assert "genetika-soulad-s-podklady.md" not in docs                # vnitřní dokument
    assert not any(p.heading.lower().startswith("pro programátora") for p in index.passages)
    assert len({p.key for p in index.passages}) == len(index.passages)
    assert max(len(p.text) for p in index.passages) <= knowledge.MAX_CHARS
    about = [p for p in index.passages if p.doc == "o-aplikaci"]
    assert len(about) > 30
    for p in about:
        assert "{%" not in p.text and "{{" not in p.text, p.key
        assert not re.search(r"</?[a-z][a-z0-9]*[\s>]", p.text), p.key        # žádné značky HTML
        assert "KolegovéKolegové" not in p.text and p.topic and p.url.endswith("#" + p.topic)
    # častá otázka je samostatná pasáž, tabulka má řádky, pojmy jsou odrážky
    assert any(p.heading == "Časté otázky › Jak přidám nový test?" for p in about)
    assert any(p.text.startswith("| Kde | Kroky |") for p in about)
    assert any("- **Hodnota dne:**" in p.text for p in about)
    assert knowledge.passage(about[0].key) is about[0] and knowledge.passage("nic") is None


def test_o_aplikaci_rika_co_ted_plati(org, settings):
    """Stránka O aplikaci volí větu podle stavu modelu – asistentka nesmí říct obojí."""
    text = "\n".join(p.text for p in knowledge.index().passages if p.topic == "zpravy")
    assert "Text** napíše aplikace z výsledků (AI je vypnutá)" in text
    assert "lokální model" not in text
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "http://127.0.0.1:1234/v1"
    settings.LLM_MODEL = "zkusebni-model"
    text = "\n".join(p.text for p in knowledge.index().passages if p.topic == "zpravy")
    assert "Text** napíše lokální model (zkusebni-model)" in text
    assert "AI je vypnutá" not in text


@pytest.mark.parametrize("question, doc, heading", [
    ("Jak změním heslo?", "o-aplikaci", "Časté otázky › Jak si změním heslo?"),
    ("Jak založím účet kolegovi?", "o-aplikaci", "Časté otázky › Jak založím účet kolegovi?"),
    ("Kde najdu zálohy?", "o-aplikaci", "Kde jsou zálohy"),
    ("Jak dlouho se uchovávají zálohy?", "o-aplikaci", "Kde jsou zálohy"),
    ("co dělá denní údržba", "provoz.md", "Co údržba dělá"),
    ("Co je časové okno u pravidla?", "pravidla.md", "Časové okno"),
    ("Jak přidám nový test?", "o-aplikaci", "Jak přidám nový test?"),
    ("Jak přidám klienta?", "o-aplikaci", "Jak přidám nového klienta?"),
    ("Jak smažu testovací den?", "o-aplikaci", "Založil jsem testovací den omylem"),
    ("jak vytisknu zprávu", "o-aplikaci", "Jak zprávu vytisknu nebo uložím jako PDF?"),
    ("sportovkyně zapomněla heslo", "o-aplikaci", "Klient zapomněl heslo"),
    ("Co znamená semafor připravenosti?", "o-aplikaci", "Semafor připravenosti"),
    ("ranní dotazník připravenosti", "vychozi-mereni-a-pripravenost.md", "Ranní dotazník"),
    ("Co jsou souvislosti mezi metodikami?", "pravidla.md", "Souvislosti mezi metodikami"),
    ("Zprávu nejde vydat", "o-aplikaci", "Zprávu nejde vydat."),
])
def test_hledani_najde_spravnou_pasaz(org, question, doc, heading):
    found = knowledge.search(question)
    assert found and len(found) <= 6
    assert found[0].doc == doc and heading in found[0].heading, [(p.doc, p.heading)
                                                                 for p in found[:3]]


def test_hledani_mimo_tema_nic_nevrati(org):
    assert knowledge.search("Jaké bude zítra počasí v Praze?") == []
    # jedno slovo nápověda zná („stojí“, „doporučení“), ale otázka je o něčem jiném
    assert knowledge.search("Kolik stojí lístek na fotbal v Edenu?") == []
    assert knowledge.search("Doporuč mi recept na svíčkovou") == []
    assert knowledge.search("jak to mám udělat") == []                # jen obecná slova
    assert knowledge.search("") == []


def test_kmen_slova():
    assert knowledge.stem("pravidlem") == knowledge.stem("pravidel") == "pravidl"
    assert len({knowledge.stem(w) for w in ("zprava", "zpravy", "zpravu", "zprave")}) == 1
    assert knowledge.stems("Jak založím účet?") == ["zaloz", "uct"]      # bez diakritiky
    # tvary, které hrubý kmen nespojí, a slova pro totéž (účet – účtu, den – dne, tisk)
    assert knowledge.stem("ucet") == knowledge.stem("uctu") == knowledge.stem("uctem")
    assert knowledge.stem("den") == knowledge.stem("dne") == knowledge.stem("dnu")
    assert knowledge.stem("vytisknu") == knowledge.stem("tisk") == knowledge.stem("tiskova")
    assert knowledge.stem("laborantka") == knowledge.stem("laborant")
    assert knowledge.stem("novy") == knowledge.stem("nova") == knowledge.stem("noveho")


def test_pasaz_se_ukaze_bezpecne():
    html = knowledge.render("Text <script>alert(1)</script> s **tučným** a `kódem`.\n\n"
                            "- první\n- druhá\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
                            "[odkaz](https://zly.example/x)")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<strong>tučným</strong>" in html and "<code>kódem</code>" in html
    assert "<ul><li>první</li><li>druhá</li></ul>" in html
    assert "<table>" in html and "<td>1</td>" in html and "---" not in html
    assert "zly.example" not in html and "odkaz" in html               # z odkazu jen text


# --- odpověď: kontrola textu modelu ----------------------------------------------------

def test_odpoved_modelu_projde_kontrolou(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    allowed = targets.for_user(admin)
    text, used = answer.clean(
        "## Postup\nJděte na [[cil:kolegove]] a pak [[ cil : KOLEGOVE ]] nebo [[cil:tajne]] "
        "či [[odkaz]] [2] [9] – viz https://zly.example/x a www.jinde.example.", 3, allowed)
    assert used == ["kolegove"]
    assert text.count("[[cil:kolegove]]") == 2 and "tajne" not in text and "[[odkaz]]" not in text
    assert "[2]" in text and "[9]" not in text
    assert "example" not in text and "##" not in text

    html = answer.render("<b>x</b> [[cil:kolegove]] platí [1].\nDruhý řádek.", allowed)
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<br>" in html
    assert f'href="{reverse("colleagues")}"' in html and 'data-asist-ukaz="#novy-kolega"' in html
    assert '<sup class="asist-zdroj">[1]</sup>' in html
    assert answer.plain("Otevřete [[cil:kolegove]].") == "Otevřete „Kolegové“."


def test_cile_jen_kam_ucet_smi(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    laborant, _ = _user(org, Role.LAB, "laborant")
    mine = targets.for_user(laborant)
    assert "kolegove" in targets.for_user(admin) and "kolegove" not in mine
    assert "provoz" not in mine and "import" in mine and "ucet" in mine
    # model odkáže, kam laborant nesmí → značka zmizí
    text, used = answer.clean("Účty jsou v [[cil:kolegove]], heslo v [[cil:ucet]].", 1, mine)
    assert used == ["ucet"] and "kolegove" not in text
    # pasáž o účtech nabídne laborantovi jen změnu hesla, správci i Kolegy
    found = knowledge.search("Jak změním heslo?")
    assert [t["key"] for t in targets.for_passages(found, mine)] == ["ucet"]
    assert [t["key"] for t in targets.for_passages(found, targets.for_user(admin))][:2] == [
        "ucet", "kolegove"]                 # nejdřív vlastní heslo, pak heslo kolegy


# --- dotaz: bez modelu -----------------------------------------------------------------

def test_dotaz_bez_modelu_ukaze_pasaze(org):
    admin, client = _user(org, Role.ADMIN, "spravce")
    page = _ask(client)
    assert page.status_code == 200
    text = page.content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.PASSAGES and q.note == answer.NO_MODEL
    assert q.question == OTAZKA and q.page == "/nastaveni/" and q.organization == org
    assert q.answer == "" and q.model == ""
    assert q.sources and q.sources[0]["dokument"] == "O aplikaci"
    assert "Jazykový model tu teď neběží" in text and "Co k tomu říká nápověda" in text
    assert "Založit účet" in text                                        # text pasáže
    assert f'href="{reverse("colleagues")}"' in text and 'data-asist-ukaz="#novy-kolega"' in text
    assert "hx-trigger" not in text                                      # není na co čekat
    assert "Pomohlo?" in text
    # panel dotaz po znovuotevření ukáže (pamatuje si ho relace prohlížeče)
    assert f"asist-dotaz-{q.token}" in client.get(reverse("assistant_panel")).content.decode()


def test_dotaz_se_uklada_bez_uctu(org):
    """Rozhodnutí: otázky anonymně. V záznamu nesmí být nic, co vede k tazateli."""
    _, client = _user(org, Role.ADMIN, "ucet_xk42")
    _ask(client)
    assert not [f.name for f in AssistantQuestion._meta.get_fields()
                if getattr(f, "related_model", None) is User]
    q = AssistantQuestion.objects.get()
    stored = " ".join(str(getattr(q, f.name)) for f in AssistantQuestion._meta.fields)
    for secret in ("ucet_xk42", "Xaverie", "Nepovědělová"):
        assert secret not in stored


def test_prazdna_a_dlouha_otazka(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    assert "Napište otázku" in _ask(client, "  ").content.decode()
    assert AssistantQuestion.objects.count() == 0
    _ask(client, "Jak nastavím pravidlo? " + "x" * 2000)
    assert len(AssistantQuestion.objects.get().question) == answer.MAX_QUESTION


def test_nenalezeno_nabidne_pripominku(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    text = _ask(client, "Jaké bude zítra počasí v Praze?").content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.NOTHING and q.sources == []
    assert "nic nenašla" in text and reverse("remark_new") in text


def test_vyzkumnik_se_smi_ptat_i_kdyz_jinak_jen_cte(org):
    _, client = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert _ask(client).status_code == 200
    q = AssistantQuestion.objects.get()
    assert client.post(reverse("assistant_rate", args=[q.token]), {"pomohlo": "1"}).status_code == 200
    # jinam výzkumník dál nezapíše
    assert client.post(reverse("subject_new"), {"first_name": "x"}).status_code == 403


# --- dotaz: s modelem ------------------------------------------------------------------

def test_dotaz_s_modelem(org, model):  # noqa: F811
    admin, client = _user(org, Role.ADMIN, "spravce")
    subject = Subject.objects.create(organization=org, code="FTVS-0042")
    identity = SubjectIdentity(subject=subject)
    identity.set_names("Bohumila", "Tajnostkářová")
    identity.save()
    # kolega bez určeného přístupu a s heslem z instalace: správce ho vidí jménem, model ne
    User.objects.create(username="stara.laborantka", organization=org, role=Role.LAB,
                        first_name="Kunhuta", last_name="Zapomenutá")
    org.maintenance_log = {"hesla_z_instalace": {"stara.laborantka": ["", True]}}
    org.save()
    model.reply = ("Účet kolegovi založíte na stránce [[cil:kolegove]] tlačítkem Nový "
                   "kolega [1]. Podrobnosti jsou na https://zly.example/navod a v "
                   "[[cil:vymysleno]] [9].")
    page = _ask(client)
    text = page.content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.ANSWERED
    assert q.model == "testovaci-model" and q.seconds is not None and q.note == ""
    assert "[[cil:kolegove]]" in q.answer and "vymysleno" not in q.answer
    assert "zly.example" not in q.answer and "[9]" not in q.answer and "[1]" in q.answer
    assert q.targets == ["kolegove"]                     # pod odpovědí jen stránka z odpovědi
    assert 'class="asist-cil"' in text and f'href="{reverse("colleagues")}"' in text
    assert "Z čeho odpověď vychází" in text and "hx-trigger" not in text
    assert "zly.example" not in text and "vymysleno" not in text

    # co model dostal: otázku, pasáže, roli, stránku a názvy kroků – nic o lidech
    body = model.requests[-1]["body"]
    assert "max_tokens" not in body
    prompt = "\n".join(m["content"] for m in body["messages"])
    assert OTAZKA in prompt and "Založit účet" in prompt
    assert "role Správce" in prompt and "/nastaveni/" in prompt
    assert "Metodika testování: Produkty" in prompt                   # název nehotového kroku
    assert "- kolegove – Kolegové" in prompt
    assert "Čeká na správce: Kolega bez určeného přístupu" in prompt
    for secret in ("spravce", "Xaverie", "Nepovědělová", "FTVS-0042", "Bohumila",
                   "Tajnostkářová", "FTVS\n", "Kunhuta", "Zapomenutá", "stara.laborantka"):
        assert secret not in prompt, secret
    assert "Jsi program, ne člověk" in body["messages"][0]["content"]


def test_model_nesmi_odkazat_kam_ucet_nesmi(org, model):  # noqa: F811
    _, client = _user(org, Role.LAB, "laborant")
    model.reply = "Účty spravuje správce v [[cil:kolegove]]; heslo si změníte v [[cil:ucet]] [1]."
    text = _ask(client, "Jak změním heslo?").content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.ANSWERED
    assert "kolegove" not in q.answer and "kolegove" not in q.targets and "ucet" in q.targets
    assert reverse("colleagues") not in text and reverse("my_account") in text
    prompt = model.requests[-1]["body"]["messages"][1]["content"]
    assert "- kolegove –" not in prompt and "- ucet –" in prompt        # ani mu ji nenabídne


def test_kdyz_model_selze_zustanou_pasaze(org, model):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    model.status = 500
    text = _ask(client).content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.FAILED and q.answer == ""
    assert q.note.startswith("Model odpověď nedal")
    assert "Model odpověď nedal" in text and "Co k tomu říká nápověda" in text
    assert "Založit účet" in text and "hx-trigger" not in text


def test_odpoved_jen_z_obecnych_reci_bez_cilu(org, model):  # noqa: F811
    """Model vrátí jen vymyšlený odkaz → po kontrole nezbude nic a zůstanou pasáže."""
    _, client = _user(org, Role.ADMIN, "spravce")
    model.reply = "[[cil:vymysleno]] https://zly.example/x"
    _ask(client)
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.FAILED and q.answer == ""
    assert q.note == "Model vrátil prázdnou odpověď."


def _faq_number(part: str) -> int:
    return next(n for n, p in enumerate(knowledge.faq(), start=1) if part in p.heading)


def _bodies(model):  # noqa: F811
    return [r["body"] for r in model.requests if "body" in r]


def test_jiste_hledani_se_modelu_na_vyber_nepta(org, model):  # noqa: F811
    """Otázka položená slovy nápovědy: model jen píše odpověď – žádné volání navíc."""
    _, client = _user(org, Role.ADMIN, "spravce")
    assert knowledge.confident(OTAZKA, knowledge.search(OTAZKA)[0])
    model.reply = "Účet založíte v [[cil:kolegove]] [1]."
    _ask(client)
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.ANSWERED and len(_bodies(model)) == 1
    assert not any(s.get("vybral_model") for s in q.sources)


def test_model_vybere_castou_otazku_kdyz_si_hledani_neni_jiste(org, model):  # noqa: F811
    """Tazatel popíše situaci jinými slovy: model vybere častou otázku a ta jde první."""
    _, client = _user(org, Role.ADMIN, "spravce")
    question = "po vydání jsem našel chybu"
    lexical = knowledge.search(question)
    assert lexical and "Ve vydané zprávě je chyba" not in lexical[0].heading
    assert not knowledge.confident(question, lexical[0])
    number = _faq_number("Ve vydané zprávě je chyba")
    model.replies = [f"{number}, 999", "Vydaná zpráva se nemění – vytvořte novou verzi [1]."]
    _ask(client, question)
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.ANSWERED and "[1]" in q.answer
    assert "Ve vydané zprávě je chyba" in q.sources[0]["nadpis"]
    assert q.sources[0]["vybral_model"] is True
    assert lexical[0].key in [s["klic"] for s in q.sources[1:]]       # hledání podle slov zůstává
    assert not any(s.get("vybral_model") for s in q.sources[1:])
    assert len(q.sources) <= answer.MAX_PASSAGES
    pick, write = _bodies(model)
    assert "max_tokens" not in pick and "max_tokens" not in write
    # výběr: model dostal jen dotaz a znění častých otázek – nic o tazateli ani o stránce
    sent = "\n".join(m["content"] for m in pick["messages"])
    assert f"{number}. Ve vydané zprávě je chyba." in sent and question in sent
    assert "1. Jak založím účet kolegovi?" in sent and "odpověz 0" in sent
    for secret in ("spravce", "Xaverie", "Nepovědělová", "/nastaveni/", "role "):
        assert secret not in sent, secret
    # psaní: vybraná otázka je pasáž [1]
    assert ("[1] O aplikaci › Časté otázky › Ve vydané zprávě je chyba."
            in write["messages"][1]["content"])
    # přehled správce řekne, že pasáž vybral model – tam se vyplatí doplnit slova do nápovědy
    assert "vybral model</span>" in client.get(reverse("assistant_questions")).content.decode()


def test_kde_hledani_nic_nenaslo_muze_vybrat_model(org, model):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    question = "přijímáme novou kolegyni na recepci"
    assert knowledge.search(question) == []
    model.replies = [str(_faq_number("Jak založím účet kolegovi")),
                     "Kolegyni založte účet na stránce [[cil:kolegove]] [1]."]
    text = _ask(client, question).content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.ANSWERED and q.targets == ["kolegove"]
    assert [s["nadpis"] for s in q.sources] == ["Časté otázky › Jak založím účet kolegovi?"]
    assert "nic nenašla" not in text and 'class="asist-cil"' in text
    assert q.seconds is not None and len(_bodies(model)) == 2


def test_mimo_tema_model_nevybere_nic(org, model):  # noqa: F811
    """Na otázku mimo aplikaci model odpoví nulou: nic se nepíše, nabídne se připomínka."""
    _, client = _user(org, Role.ADMIN, "spravce")
    model.reply = "0"
    text = _ask(client, "Jaké bude zítra počasí v Praze?").content.decode()
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.NOTHING and q.sources == [] and q.answer == ""
    assert "nic nenašla" in text and reverse("remark_new") in text and "hx-trigger" not in text
    assert len(_bodies(model)) == 1                                    # jen výběr, žádné psaní
    # jen z obecných slov se model nevolá vůbec
    _ask(client, "jak to mám udělat")
    assert len(_bodies(model)) == 1


def test_nejasny_vyber_modelu_nic_nezmeni(org, model):  # noqa: F811
    """Model místo čísel píše, vymýšlí čísla nebo selže: zůstane hledání podle slov."""
    _, client = _user(org, Role.ADMIN, "spravce")
    question = "po vydání jsem našel chybu"
    lexical = [p.key for p in knowledge.search(question, limit=answer.MAX_PASSAGES)]
    for reply in ("Myslím, že uživatel se ptá na opravu vydané zprávy, tedy na otázku číslo "
                  "42, případně na otázku 43 nebo 44.", "999, 0, -5", "žádná"):
        AssistantQuestion.objects.all().delete()
        model.replies = [reply, "Odpověď z pasáží [1]."]
        _ask(client, question)
        q = AssistantQuestion.objects.get()
        assert q.status == AssistantQuestion.Status.ANSWERED, reply
        assert [s["klic"] for s in q.sources] == lexical, reply
    # nic nenalezeno a model na výběr neodpoví → „nic nenašla“, ne chyba
    AssistantQuestion.objects.all().delete()
    model.status = 500
    _ask(client, "přijímáme novou kolegyni na recepci")
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.NOTHING and q.note == ""


def test_vyber_modelu_jen_cisla_ze_seznamu():
    entries = ["a", "b", "c", "d", "e"]
    assert answer._picked("2, 5", entries) == ["b", "e"]
    assert answer._picked(" 3 ", entries) == ["c"]
    assert answer._picked("Čísla: 4 a 1.", entries) == ["d", "a"]      # pořadí podle modelu
    assert answer._picked("1, 1, 2, 3, 4", entries) == ["a", "b", "c"]  # každá jednou, nejvýš tři
    assert answer._picked("**2**, `5`", entries) == ["b", "e"] == answer._picked("[2, 5]", entries)
    assert answer._picked("2. Druhá otázka?\n4) Čtvrtá otázka?", entries) == ["b", "d"]  # opsané
    assert answer._picked("0", entries) == [] and answer._picked("6, 77", entries) == []
    assert answer._picked("", entries) == [] and answer._picked(None, entries) == []
    # věta, vysvětlování ani záporné číslo nejsou výčet čísel – nevybere se nic
    assert answer._picked("Hodí se 2, protože se ptá na 3 věci", entries) == []
    assert answer._picked("2, -5", entries) == [] and answer._picked("2\nnevím", entries) == []
    assert answer._picked("2, " * answer.PICK_REPLY, entries) == []
    assert answer._picked("12. 40.", entries) == [] and answer._picked("1240", entries) == []
    assert answer._picked("Odpověď: 3", entries) == ["c"] and answer._picked("2 4", entries) == ["b", "d"]
    # dlouhá řada číslic se odmítne hned (žádné zdlouhavé zkoušení, jak ji rozdělit)
    assert answer._picked("1" * (answer.PICK_REPLY - 1) + "x", entries) == []
    assert answer._picked("٢", entries) == []                          # jiné číslice než 0–9


def test_psani_na_pozadi_a_cekani(org, settings):
    """Dokud model píše, karta se doptává; druhý dotaz počká; zaseknuté psaní se uvolní."""
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "http://127.0.0.1:9/v1"
    admin, client = _user(org, Role.ADMIN, "spravce")
    started = []
    original, answer._start = answer._start, lambda pk, context: started.append(pk)
    try:
        text = _ask(client).content.decode()
    finally:
        answer._start = original
    q = AssistantQuestion.objects.get()
    assert started == [q.pk] and q.is_writing
    assert 'hx-trigger="every 2s"' in text and "Píšu odpověď z nápovědy" in text
    assert reverse("assistant_answer", args=[q.token]) in text
    assert "Pomohlo?" not in text
    assert "Ještě píšu odpověď" in _ask(client, "Kde najdu zálohy?").content.decode()
    assert AssistantQuestion.objects.count() == 1

    polled = client.get(reverse("assistant_answer", args=[q.token])).content.decode()
    assert 'hx-trigger="every 2s"' in polled
    AssistantQuestion.objects.filter(pk=q.pk).update(
        created_at=timezone.now() - timedelta(hours=2))
    polled = client.get(reverse("assistant_answer", args=[q.token])).content.decode()
    q.refresh_from_db()
    assert q.status == AssistantQuestion.Status.FAILED and "neodpověděl včas" in q.note
    assert "hx-trigger" not in polled and "Co k tomu říká nápověda" in polled
    assert _ask(client, "Kde najdu zálohy?").status_code == 200
    assert AssistantQuestion.objects.count() == 2


# --- vyzvednutí, hodnocení, přehled pro správce ----------------------------------------

def test_odpoved_si_vyzvedne_jen_tazatel(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    _, other = _user(org, Role.ADMIN, "druhy")
    _ask(client)
    q = AssistantQuestion.objects.get()
    assert client.get(reverse("assistant_answer", args=[q.token])).status_code == 200
    assert other.get(reverse("assistant_answer", args=[q.token])).status_code == 403
    assert other.post(reverse("assistant_rate", args=[q.token]), {"pomohlo": "0"}).status_code == 403
    q.refresh_from_db()
    assert q.helpful is None
    assert f"asist-dotaz-{q.token}" not in other.get(reverse("assistant_panel")).content.decode()


def test_hodnoceni_a_prehled_dotazu(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    _, laborant = _user(org, Role.LAB, "laborant")
    _ask(laborant)
    _ask(laborant, "Jaké bude zítra počasí v Praze?")
    found, nothing = AssistantQuestion.objects.order_by("created_at")
    done = laborant.post(reverse("assistant_rate", args=[found.token]), {"pomohlo": "0"})
    assert "nepomohla" in done.content.decode()
    found.refresh_from_db()
    assert found.helpful is False
    cizi = Organization.objects.create(name="Jiné", short_name="jine")
    AssistantQuestion.objects.create(organization=cizi, question="Cizí dotaz o něčem jiném")

    url = reverse("assistant_questions")
    assert laborant.get(url).status_code == 403                       # jen správce
    assert section_rule(url, "GET") == "manage"                       # hlídá to i middleware
    page = client.get(url)
    text = page.content.decode()
    assert page.status_code == 200 and "Ukládají se bez jména" in text
    assert OTAZKA in text and "počasí" in text and "Cizí dotaz" not in text
    assert "všechny (2)" in text and "bez odpovědi (1)" in text and "nepomohlo (1)" in text
    assert "laborant" not in text.replace("Laborant", "")             # žádné jméno účtu
    only = client.get(url + "?jen=bez").content.decode()
    assert "počasí" in only and OTAZKA not in only
    only = client.get(url + "?jen=nepomohlo").content.decode()
    assert OTAZKA in only and "počasí" not in only
