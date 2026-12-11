"""
Asistentka (12/2026): poradí, co teď (kroky napříč aplikací s větou proč), ukáže kde
(zvýraznění místa, průvodci přes stránky) a odpovídá na dotazy k aplikaci z nápovědy.

Hlídá se hlavně to, co bylo rozhodnuto: jen pro laboratoř; asistentka sama nic nemění;
jazykový model dostane otázku, pasáže nápovědy, roli, stránku a názvy nehotových kroků –
nic o sportovcích ani o tazateli; odkázat smí jen na stránky, na které účet smí; dotaz
se ukládá bez účtu a odpověď si vyzvedne jen prohlížeč, který se ptal.
"""

import re
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.assistant import answer, knowledge, targets, todo, tours
from apps.assistant.models import AssistantQuestion
from apps.core import access
from apps.core.middleware import section_rule
from apps.core.models import Organization, Role, User
from apps.genetics.models import GeneCard
from apps.genetics.seed import seed_domains
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.rules.models import Rule, Severity
from apps.subjects.models import Subject, SubjectIdentity
from tests.test_genetika import _card, _variant
from tests.test_llm import model  # noqa: F401  (fixtura: model na místním serveru)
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
                assert todo.why(section.key, step["title"]), (section.key, step["title"])
                seen += 1
    assert seen > 25


def test_co_ted_podle_role(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    data = todo.overview(admin)
    groups = {g["key"]: g for g in data["groups"]}
    assert "pracoviste" in groups and "metodika" not in groups
    items = groups["pracoviste"]["required"]
    assert items and all(i["why"] and i["url"] for i in items)
    # normy, pravidla a genetiku má správce podrobně ve vlastních částech – ne dvakrát
    shown = {i["title"] for i in items + groups["pracoviste"]["optional"]}
    assert "Kolegové" in shown and not {"Normy a pravidla", "Genetika"} & shown
    assert {"normy", "pravidla", "genetika"} <= set(groups)
    assert data["pending"] == sum(len(g["required"]) for g in data["groups"])
    assert not data["read_only"]

    laborant, _ = _user(org, Role.LAB, "laborant")
    lab_groups = [g["key"] for g in todo.overview(laborant)["groups"]]
    assert lab_groups == ["dnes"]

    metodik, _ = _user(org, Role.METHODOLOGIST, "metodik")
    met = {g["key"]: g for g in todo.overview(metodik)["groups"]}
    assert "metodika" in met and "pracoviste" not in met and "pravidla" in met
    # krok, který nastavuje správce, metodik vidí bez tlačítka
    blocked = [i for g in met.values() for i in g["required"] + g["optional"] if i["blocked"]]
    assert blocked and all(not i["url"] for i in blocked)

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
    assert [w["url"] for w in waiting if "Karta" in w["title"]] == [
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
    page = client.get(reverse("workplace")).content.decode()
    assert 'data-asist-otevrit' in page and "js/asistentka.js" in page
    assert "Program, ne člověk" in page
    # kroky stránky čte asistentka přímo ze stránky – nikam se neposílají
    assert 'data-asist-postup="' in page and "data-asist-krok" in page
    assert 'data-hotovo="0"' in page and 'data-nazev="Kolegové"' in page


def test_panel_vyzkumnika_nic_nenastavuje(org):
    _, client = _user(org, Role.RESEARCHER, "vyzkumnik")
    page = client.get(reverse("assistant_panel")).content.decode()
    assert "nic nenastavuje ani nezapisuje" in page
    assert "Pro váš účet tu žádný průvodce není." in page
    assert "Dotazy asistentce" not in page                                   # jen správce


# --- průvodci --------------------------------------------------------------------------

def test_pruvodci_podle_opravneni(org):
    admin, _ = _user(org, Role.ADMIN, "spravce")
    assert [t["key"] for t in tours.for_user(admin)] == ["pracoviste", "den", "pravidlo",
                                                         "karta", "import"]
    laborant, _ = _user(org, Role.LAB, "laborant")
    assert [t["key"] for t in tours.for_user(laborant)] == ["den", "import"]
    metodik, _ = _user(org, Role.METHODOLOGIST, "metodik")
    assert [t["key"] for t in tours.for_user(metodik)] == ["pravidlo"]
    vyzkumnik, _ = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert tours.for_user(vyzkumnik) == []
    # krok záznamu (den, zpráva, karta) nemá pevnou adresu – čeká, až si ho uživatel otevře
    den_tour = next(t for t in tours.for_user(admin) if t["key"] == "den")
    assert den_tour["steps"][0]["url"] == reverse("session_create")
    assert den_tour["steps"][1]["url"] == "" and den_tour["steps"][1]["path"].startswith("^")
    assert den_tour["steps"][2]["via"]["target"] == "#nahrat"                # kudy k záznamu


def _has(html: str, selector: str) -> bool:
    first = selector.split()[0]
    if first.startswith("#"):
        return f'id="{first[1:]}"' in html
    return f"<{selector.split()[-1]}" in html                     # „main h1“, „main form“


def test_kroky_pruvodcu_maji_na_strance_sve_misto(org):
    """Každý krok s pevnou adresou: stránka se otevře a je na ní, co má průvodce zvýraznit."""
    admin, client = _user(org, Role.ADMIN, "spravce")
    checked = 0
    for tour in tours.for_user(admin):
        for step in tour["steps"]:
            if not step["url"]:
                continue
            page = client.get(step["url"])
            assert page.status_code == 200, (tour["key"], step["title"])
            assert _has(page.content.decode(), step["target"]), (tour["key"], step["title"],
                                                                 step["target"])
            checked += 1
    assert checked >= 13
    # i cíle „otevřít a ukázat“ z odpovědí a z „Co teď“
    for key, target in targets.for_user(admin).items():
        page = client.get(target["url"])
        assert page.status_code == 200, key
        if target["selector"]:
            assert _has(page.content.decode(), target["selector"]), (key, target["selector"])


def test_kroky_pruvodce_na_zaznamech(org, den):  # noqa: F811
    """Testovací den, zadávání, zpráva a pravidlo: místa, která průvodce zvýrazňuje."""
    admin, client = _user(org, Role.ADMIN, "spravce")
    session, run = den["session"], den["run"]
    _measure(run, den["cmj_m"], 30, 31, 30.5)
    report = report_services.build_draft(session, user=admin, audience=Audience.ATHLETE)
    rule = Rule.objects.create(organization=org, code="cmj_nizko", name="Nízký výskok",
                               severity=Severity.LOW, finding_template="Výskok je nízký.",
                               condition={"metric": "cmj_m", "op": "<", "value": 20})
    pages = {
        tours.SESSION: reverse("session_detail", args=[session.pk]),
        tours.RUN: reverse("run_entry", args=[run.pk]),
        tours.REPORT: reverse("report_detail", args=[report.pk]),
        tours.RULE: reverse("rule_edit", args=[rule.pk]),
    }
    checked = 0
    for tour in tours.for_user(admin):
        for step in tour["steps"]:
            for path, selector in ((step["path"], step["target"]),
                                   *(((step["via"]["path"], step["via"]["target"]),)
                                     if step.get("via") else ())):
                url = pages.get(path)
                if url is None:
                    continue
                assert re.search(path, url), (path, url)
                page = client.get(url)
                assert page.status_code == 200, url
                assert _has(page.content.decode(), selector), (tour["key"], step["title"],
                                                               selector)
                checked += 1
    assert checked >= 8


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
    assert "Souhrn** napíše šablona (AI je vypnutá)" in text and "lokální model" not in text
    settings.LLM_ENABLED = True
    settings.LLM_BASE_URL = "http://127.0.0.1:1234/v1"
    settings.LLM_MODEL = "zkusebni-model"
    text = "\n".join(p.text for p in knowledge.index().passages if p.topic == "zpravy")
    assert "Souhrn** napíše lokální model (zkusebni-model)" in text
    assert "AI je vypnutá" not in text


@pytest.mark.parametrize("question, doc, heading", [
    ("Jak změním heslo?", "pristupy.md", "Heslo"),
    ("Jak založím účet kolegovi?", "o-aplikaci", "Jak založit účet kolegovi"),
    ("Kde najdu zálohy?", "provoz.md", ""),
    ("Co je časové okno u pravidla?", "pravidla.md", "Časové okno"),
    ("Jak přidám nový test?", "o-aplikaci", "Jak přidám nový test?"),
    ("Jak přidám sportovce?", "o-aplikaci", "Sportovci"),
    ("Co znamená semafor připravenosti?", "vychozi-mereni-a-pripravenost.md", ""),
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
    assert knowledge.stems("Jak založím účet?") == ["zaloz", "ucet"]     # bez diakritiky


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
    assert f'href="{reverse("colleagues")}"' in html and 'data-asist-ukaz="#novy-ucet"' in html
    assert '<sup class="asist-zdroj">[1]</sup>' in html
    assert answer.plain("Otevřete [[cil:kolegove]].") == "Otevřete „Kolegové a přístupy“."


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
        "kolegove", "ucet"]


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
    assert "Nový účet kolegy" in text                                    # text pasáže
    assert f'href="{reverse("colleagues")}"' in text and 'data-asist-ukaz="#novy-ucet"' in text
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
    assert client.post(reverse("remark_new"), {"text": "x"}).status_code == 403


# --- dotaz: s modelem ------------------------------------------------------------------

def test_dotaz_s_modelem(org, model):  # noqa: F811
    admin, client = _user(org, Role.ADMIN, "spravce")
    subject = Subject.objects.create(organization=org, code="FTVS-0042")
    identity = SubjectIdentity(subject=subject)
    identity.set_names("Bohumila", "Tajnostkářová")
    identity.save()
    model.reply = ("Účet kolegovi založíte na stránce [[cil:kolegove]] tlačítkem Nový účet "
                   "kolegy [1]. Podrobnosti jsou na https://zly.example/navod a v "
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
    assert OTAZKA in prompt and "Nový účet kolegy" in prompt
    assert "role Správce" in prompt and "/nastaveni/" in prompt
    assert "Nastavení pracoviště: Kolegové" in prompt                 # název nehotového kroku
    assert "- kolegove – Kolegové a přístupy" in prompt
    for secret in ("spravce", "Xaverie", "Nepovědělová", "FTVS-0042", "Bohumila",
                   "Tajnostkářová", "FTVS\n"):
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
    assert "Nový účet kolegy" in text and "hx-trigger" not in text


def test_odpoved_jen_z_obecnych_reci_bez_cilu(org, model):  # noqa: F811
    """Model vrátí jen vymyšlený odkaz → po kontrole nezbude nic a zůstanou pasáže."""
    _, client = _user(org, Role.ADMIN, "spravce")
    model.reply = "[[cil:vymysleno]] https://zly.example/x"
    _ask(client)
    q = AssistantQuestion.objects.get()
    assert q.status == AssistantQuestion.Status.FAILED and q.answer == ""
    assert q.note == "Model vrátil prázdnou odpověď."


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
    assert page.status_code == 200 and "bez jména účtu" in text
    assert OTAZKA in text and "počasí" in text and "Cizí dotaz" not in text
    assert "všechny (2)" in text and "bez odpovědi (1)" in text and "nepomohlo (1)" in text
    assert "laborant" not in text.replace("Laborant", "")             # žádné jméno účtu
    only = client.get(url + "?jen=bez").content.decode()
    assert "počasí" in only and OTAZKA not in only
    only = client.get(url + "?jen=nepomohlo").content.decode()
    assert OTAZKA in only and "počasí" not in only
