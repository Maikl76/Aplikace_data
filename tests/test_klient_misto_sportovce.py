"""
Klient místo sportovce (12/2026): v aplikaci se testovaný člověk jmenuje klient – nemusí
sportovat, objednává si produkt a s ním testování. Hlídá se tu, že se staré slovo nevrátí,
a že dál fungují starší odkazy (záložky, e‑maily, vytištěné QR karty) i uložená data.
"""

import ast
import importlib
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.conf import settings
from django.test import Client
from django.urls import reverse

from apps.core.models import Organization, Role, User
from apps.subjects.models import Subject, SubjectIdentity

ROOT = Path(settings.BASE_DIR)
OLD = re.compile(r"(?i)\bsportov(ec|ce|ci|cem|cích|ců|cům|kyně|kyni|kyň)\b")
# slova pro hledání v nápovědě, hodnoty formulářů a adres nejsou text pro čtenáře
NOT_TEXT = re.compile(r'\{#.*?#\}|\{%\s*comment.*?endcomment\s*%\}|\{%.*?%\}|\{\{.*?\}\}|'
                      r'data-slova="[^"]*"|<script.*?</script>|'
                      r'\b(?:id|name|value|for|href|action|data-cil|aria-controls|:id|x-[\w.:]+)="[^"]*"',
                      re.S)


def test_v_sablonach_neni_sportovec():
    """Texty stránek, zpráv i nápovědy: klient. Sport a sportovní zůstávají, to je něco jiného."""
    left = []
    for path in sorted((ROOT / "templates").rglob("*.html")):
        text = NOT_TEXT.sub(" ", path.read_text(encoding="utf-8"))
        left += [f"{path.relative_to(ROOT)}: …{text[max(0, m.start() - 40):m.end() + 20]}…"
                 for m in OLD.finditer(text)]
    assert not left, "\n".join(left)


def test_popisky_poli_a_voleb_mluvi_o_klientovi():
    left = []
    for model in django_apps.get_models():
        if not model.__module__.startswith("apps."):
            continue
        texts = [model._meta.verbose_name, model._meta.verbose_name_plural]
        for f in model._meta.get_fields():
            texts += [getattr(f, "verbose_name", ""), getattr(f, "help_text", "")]
            texts += [label for _, label in getattr(f, "choices", None) or ()]
        left += [f"{model.__name__}: {t}" for t in texts if OLD.search(str(t or ""))]
    assert not left, "\n".join(left)


# soubory, kde slovo zůstat má: otázky k hledání, skupiny ve studiích, zadání pro model, jméno souboru
SPORTOVCI_ZUSTAVAJI = {
    "assistant/trial_questions.py", "catalog/seed_data.py", "catalog/client_texts.py",
    "catalog/norm_ai.py", "catalog/threshold_ai.py", "evidence/ai_draft.py",
    "evidence/insight_ai.py", "genetics/research.py"}


def _texts(path):
    """Textové konstanty souboru bez dokumentačních řetězců: (řádek, text)."""
    tree, docs = ast.parse(path.read_text(encoding="utf-8")), set()
    for node in ast.walk(tree):
        first = (getattr(node, "body", None) or [None])[0] if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) else None
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            docs.add(id(first.value))
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_hlasky_a_popisky_v_kodu_mluvi_o_klientovi():
    """Hlášky, kroky postupů a texty zpráv jsou v Pythonu. Samotné „sportovec“ je klíč, ne text."""
    left = []
    for path in sorted((ROOT / "apps").rglob("*.py")):
        name = str(path.relative_to(ROOT / "apps"))
        if "migrations" in path.parts or name in SPORTOVCI_ZUSTAVAJI:
            continue
        left += [f"{name}:{line}: {text.strip()[:90]}" for line, text in _texts(path)
                 if " " in text.strip() and OLD.search(text)]
    assert not left, "\n".join(left)


@pytest.fixture
def spravce(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = User.objects.create(username="admin", role=Role.ADMIN, organization=org,
                                is_superuser=True)
    client = Client()
    client.force_login(admin)
    return SimpleNamespace(org=org, admin=admin, client=client,
                           subject=Subject.objects.create(organization=org, code="FTVS-0001"))


def test_stare_adresy_vedou_na_nove(spravce):
    """Vytištěná QR karta a záložka z doby, kdy sekce začínala /sportovci/, fungují dál."""
    pk = spravce.subject.pk
    qr = spravce.client.get(f"/sportovci/{pk}/dnes/")
    assert qr.status_code == 302 and qr.url == f"/klienti/{pk}/dnes/"
    assert spravce.client.get("/sportovci/?neaktivni=1&q=a").url == "/klienti/?neaktivni=1&q=a"
    assert spravce.client.get(f"/genetika/sportovec/{pk}/").url == f"/genetika/klient/{pk}/"
    # rozepsaný formulář otevřený před aktualizací se odešle na novou adresu i s obsahem
    assert spravce.client.post(f"/sportovci/{pk}/upravit/", {"a": "b"}).status_code == 307
    assert reverse("subject_detail", args=[pk]) == f"/klienti/{pk}/"


def test_stara_adresa_nedava_prava_navic(spravce):
    """Práva hlídá nová adresa: trenér se na kartu nedostane ani starou cestou."""
    coach = User.objects.create(username="trener", role=Role.COACH, organization=spravce.org)
    client = Client()
    client.force_login(coach)
    page = client.get(f"/sportovci/{spravce.subject.pk}/", follow=True)
    assert page.request["PATH_INFO"].startswith("/trener/")
    assert Client().get(f"/genetika/sportovec/{spravce.subject.pk}/",
                        follow=True).request["PATH_INFO"].startswith("/ucet/prihlaseni/")


def test_testovaci_den_pozna_klienta_i_ze_stareho_odkazu(spravce):
    pk = spravce.subject.pk
    for param in ("klient", "sportovec"):
        page = spravce.client.get(reverse("session_create") + f"?{param}={pk}").content.decode()
        assert re.search(rf'name="subject"[^>]*value="{pk}"', page), param


def test_pravidla_dsi_v_databazi_dostanou_nove_zneni(db):
    """Migrace mění jen přesné znění dodané aplikací; vlastní text pracoviště nechá být."""
    from apps.rules.models import Rule

    seed = ("Dynamic Strength Index {value_txt} je pod orientační hranicí {threshold_txt}: "
            "sportovec v dynamickém pohybu využije jen menší část své maximální síly.")
    a = Rule.objects.create(code="a", name="A", condition={}, finding_template=seed,
                            recommendation_template="")
    b = Rule.objects.create(code="b", name="B", condition={}, recommendation_template="",
                            finding_template="Náš sportovec potřebuje odpočinek.")
    migration = importlib.import_module("apps.rules.migrations.0008_klient_misto_sportovce")
    migration.forwards(django_apps, None)
    a.refresh_from_db()
    b.refresh_from_db()
    assert "klient v dynamickém pohybu využije jen menší část" in a.finding_template
    assert b.finding_template == "Náš sportovec potřebuje odpočinek."
    migration.backwards(django_apps, None)
    a.refresh_from_db()
    assert a.finding_template == seed


def test_ukazkovy_ucet_se_prejmenuje_a_heslo_zustane(db, settings):
    """Starší ukázka má účet „sportovec“; po aktualizaci je z něj „klient“, ne druhý účet."""
    from cryptography.fernet import Fernet
    from django.core.management import call_command

    settings.DEMO_MODE = True
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    subjects = [Subject.objects.create(organization=org, code=f"FTVS-{i:04d}") for i in (1, 2, 3)]
    old = User(username="sportovec", role=Role.ATHLETE, organization=org)
    old.set_password("puvodni-heslo-123")
    old.save()
    SubjectIdentity.objects.create(subject=subjects[0], user=old)
    call_command("ukazkove_ucty", heslo="nove-heslo-12345", verbosity=0)
    old.refresh_from_db()
    assert old.username == "klient" and old.check_password("puvodni-heslo-123")
    assert not User.objects.filter(username="sportovec").exists()
    assert User.objects.filter(role=Role.ATHLETE).count() == 2          # klient a rodič


# funkce, které skriptům dává prohlížeč nebo Alpine
Z_PROHLIZECE = {"$dispatch", "$nextTick", "$watch", "closest", "querySelector", "querySelectorAll",
                "select", "reset", "focus", "blur", "submit", "click"}


def test_skripty_volaji_jen_funkce_ktere_maji():
    """
    Přejmenování funkce ve skriptu stránky musí projít i všemi místy, kde se volá: v Kolegové
    → Přístup jinak zmizel souhrn „Co účet uvidí a smí“.
    """
    chybi = []
    for soubor in [*ROOT.glob("static/js/*.js"), *ROOT.glob("templates/**/*.html")]:
        text = soubor.read_text(encoding="utf-8")
        for jmeno in set(re.findall(r"\bthis\.([A-Za-z_$][\w$]*)\(", text)) - Z_PROHLIZECE:
            if not re.search(rf"(?<![\w.$]){re.escape(jmeno)}\s*(\([^)]*\)\s*\{{|[:=])", text):
                chybi.append(f"{soubor.relative_to(ROOT)}: {jmeno}()")
    assert chybi == []
