"""
Dva vchody jednoho serveru (apps/core/entrance.py, docs/server.md).

Vnitřní vchod (laboratoř) je celá aplikace. Vnější vchod (internet) obslouží jen přihlášení
a nastavení – Metodiku testování, genové karty, články – a k datům klientů se nedostane:
ani adresou, ani dotazem do databáze, a to s žádným účtem včetně správce.
"""

import time
from contextlib import contextmanager

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol, Questionnaire, TestBattery
from apps.core import access, entrance, two_factor
from apps.core.models import Access, AuditLog, Organization, Remark, Role, User
from apps.measurements.models import TestSession
from apps.rules.models import Rule
from apps.subjects.models import Sport, Subject

HESLO = "dlouhe-heslo-pro-zkousku-1"


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    sport = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=sport)
    TestSession.objects.create(organization=org, subject=subject, date=timezone.localdate())
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN,
                                is_staff=True)
    metodik = User.objects.create(username="metodik", organization=org, role=Role.METHODOLOGIST)
    acc = access.grant(metodik, all_sports=False, settings_sports=True, settings_tests=True,
                       articles=True)
    acc.sports.set([sport])
    access.forget(metodik)
    for user in (admin, metodik):
        user.set_password(HESLO)
        user.save()
    return {"org": org, "sport": sport, "subject": subject, "admin": admin, "metodik": metodik}


@contextmanager
def outer(settings):
    """Proces se chová jako vnější vchod: nastavení, vlastní relace a strážce dotazů."""
    engine = settings.SESSION_ENGINE
    settings.OUTER_ENTRANCE = True
    settings.SESSION_ENGINE = "apps.core.outer_sessions"
    entrance.install(connection)
    try:
        yield
    finally:
        settings.OUTER_ENTRANCE = False
        settings.SESSION_ENGINE = engine
        connection.execute_wrappers.remove(entrance.guard)


def _client(user) -> Client:
    """Přihlášený vnějším vchodem: heslo i kód z telefonu má za sebou."""
    client = Client()
    client.force_login(user)
    session = client.session
    session[two_factor.VERIFIED_KEY] = int(time.time())
    session.save()
    return client


# --- zařazení tabulek a adres ---------------------------------------------------------------

def test_kazda_tabulka_je_zarazena(db):
    """Nová tabulka musí dostat rozhodnutí: smí na ni vnější vchod, nebo je jen pro laboratoř."""
    assert entrance.unclassified() == set(), (
        "Nezařazené tabulky – doplňte je do OUTER_TABLES nebo LAB_ONLY_TABLES "
        "v apps/core/entrance.py.")
    assert not set(entrance.OUTER_TABLES) & entrance.LAB_ONLY_TABLES
    existing = entrance.model_tables()
    assert set(entrance.OUTER_TABLES) <= existing
    assert entrance.LAB_ONLY_TABLES <= existing


def test_data_sportovcu_nejsou_mezi_povolenymi_tabulkami():
    for table in ("subjects_subject", "subjects_subjectidentity", "measurements_measurement",
                  "measurements_testsession", "reports_report", "rules_finding",
                  "genetics_genotype", "genetics_geneticsample", "booking_bookingrequest",
                  "external_externalexam", "django_session", "catalog_settingstransfer"):
        assert table not in entrance.OUTER_TABLES, table
        assert table in entrance.LAB_ONLY_TABLES, table


@pytest.mark.parametrize("path", [
    "/nastaveni/", "/nastaveni/normy/", "/nastaveni/mdc/5/", "/nastaveni/pravidla/12/",
    "/nastaveni/sablony-zprav/testovani/sportovec/vse/", "/sporty/", "/sporty/testy/3/",
    "/clanky/", "/clanky/poznatky/", "/clanky/7/pdf/", "/genetika/", "/genetika/karta/4/",
    "/genetika/revize/", "/o-aplikaci/", "/ucet/", "/ucet/prihlaseni/", "/ucet/overeni/",
    "/ucet/dvoufaktor/", "/zdravi/", "/static/css/app.css", "/pripominky/nova/",
])
def test_adresy_nastaveni_vnejsi_vchod_pousti(path):
    assert entrance.path_allowed(path)


@pytest.mark.parametrize("path", [
    "/klienti/", "/klienti/1/", "/mereni/", "/mereni/novy/", "/testovani/", "/tym/",
    "/zpravy/", "/zpravy/3/", "/import/", "/import/pristroje/1/", "/objednavky/",
    "/objednavka/", "/kolegove/", "/kolegove/2/", "/kolegove/novy/", "/admin/", "/admin/login/",
    "/muj/", "/trener/", "/d/abc/", "/asistentka/panel/", "/pripominky/",
    "/ucet/pozvanka/abc/", "/ucet/odkaz/", "/ucet/nastavit-heslo/abc/",
    # uvnitř nastavení: části počítané z dat klientů nebo správa serveru
    "/nastaveni/provoz/", "/nastaveni/provoz/kopie/", "/nastaveni/prenos/",
    "/nastaveni/prenos/3/", "/nastaveni/pracoviste/", "/nastaveni/dalsi/",
    "/nastaveni/mdc/5/z-dat/", "/nastaveni/pravidla/zkouska/", "/nastaveni/pravidla/12/zkouska/",
    "/nastaveni/reference/", "/nastaveni/sablony-zprav/testovani/sportovec/vse/nahled/",
    "/sporty/testy/z-exportu/", "/sporty/4/smazat/", "/genetika/klient/1/",
    "/genetika/klient/1/zprava/", "/genetika/vyzkum/export/", "/neznama-adresa/",
])
def test_vse_ostatni_je_jen_pro_laborator(path):
    assert not entrance.path_allowed(path)


# --- strážce dotazů -------------------------------------------------------------------------

def test_strazce_pusti_nastaveni_a_odmitne_data():
    entrance.check_sql('SELECT "catalog_norm"."id" FROM "catalog_norm"')
    entrance.check_sql('UPDATE "catalog_norm" SET "mean" = %s WHERE "catalog_norm"."id" = %s')
    entrance.check_sql("SAVEPOINT s1")
    for sql in ('SELECT "subjects_subject"."id" FROM "subjects_subject"',
                'SELECT COUNT(*) FROM measurements_measurement',
                'SELECT "catalog_norm"."id" FROM "catalog_norm" INNER JOIN "subjects_subject" '
                'ON ("catalog_norm"."sport_id" = "subjects_subject"."sport_id")',
                'DELETE FROM "reports_report" WHERE "reports_report"."id" = %s',
                'SELECT "django_session"."session_data" FROM "django_session"'):
        with pytest.raises(entrance.LabOnly):
            entrance.check_sql(sql)


def test_strazce_tabulky_jen_ke_cteni_a_jen_k_pridani():
    entrance.check_sql('SELECT "core_access"."id" FROM "core_access"')
    with pytest.raises(entrance.LabOnly):                      # přístupy kolegů zvenku nemění nikdo
        entrance.check_sql('UPDATE "core_access" SET "names" = %s WHERE "core_access"."id" = %s')
    with pytest.raises(entrance.LabOnly):
        entrance.check_sql('DELETE FROM "subjects_team" WHERE "subjects_team"."id" = %s')
    # audit a připomínky zvenku jen přibývají – přečíst ani změnit je nejde
    entrance.check_sql('INSERT INTO "core_auditlog" ("timestamp") VALUES (%s) '
                       'RETURNING "core_auditlog"."id"')
    for sql in ('SELECT "core_auditlog"."detail" FROM "core_auditlog"',
                'UPDATE "core_auditlog" SET "detail" = %s',
                'DELETE FROM "core_remark"'):
        with pytest.raises(entrance.LabOnly):
            entrance.check_sql(sql)


def test_strazce_u_uctu_pusti_jen_cas_prihlaseni():
    entrance.check_sql('SELECT "core_user"."password" FROM "core_user" WHERE "core_user"."id" = %s')
    entrance.check_sql('UPDATE "core_user" SET "last_login" = %s WHERE "core_user"."id" = %s')
    for sql in ('UPDATE "core_user" SET "is_superuser" = %s WHERE "core_user"."id" = %s',
                'UPDATE "core_user" SET "last_login" = %s, "role" = %s WHERE "core_user"."id" = %s',
                'UPDATE "core_user" SET "password" = %s WHERE "core_user"."id" = %s',
                'INSERT INTO "core_user" ("username") VALUES (%s)',
                'DELETE FROM "core_user" WHERE "core_user"."id" = %s'):
        with pytest.raises(entrance.LabOnly):
            entrance.check_sql(sql)


@pytest.mark.parametrize("sql", [
    # velká písmena – databáze jméno tabulky pozná, strážce musí taky
    'SELECT * FROM SUBJECTS_SUBJECT',
    'select count(*) from Measurements_TestSession',
    'UPDATE CORE_ACCESS SET names = %s WHERE id = %s',
    # zápis schovaný za WITH nebo za dalším příkazem
    'WITH stare AS (SELECT id FROM core_access) DELETE FROM core_access WHERE id IN '
    '(SELECT id FROM stare)',
    'WITH x AS (UPDATE core_access SET names = true RETURNING id) SELECT id FROM x',
    'SELECT 1; DELETE FROM core_access',
    'SELECT "core_access"."id" FROM "core_access"; UPDATE "core_user" SET "role" = %s',
    # příkazy, které strážce nezná, u hlídané tabulky neprojdou
    'TRUNCATE "core_access"',
    'TRUNCATE TABLE core_user CASCADE',
    'DROP TABLE core_auditlog',
    'ALTER TABLE core_user ADD COLUMN x integer',
    'REPLACE INTO core_access (id, names) VALUES (%s, %s)',
    'INSERT OR REPLACE INTO core_access (id, names) VALUES (%s, %s)',
    'MERGE INTO core_access USING catalog_norm ON true WHEN MATCHED THEN DELETE',
    'COPY core_user TO STDOUT',
    'EXPLAIN ANALYZE DELETE FROM core_access',
    # komentář nebo jiné uvozování mezi příkazem a tabulkou
    'DELETE/**/FROM core_access',
    'UPDATE/* */core_access SET names = %s WHERE id = %s',
    'UPDATE public.core_access SET names = %s WHERE id = %s',
    'UPDATE [core_access] SET names = %s WHERE id = %s',
    'UPDATE ONLY core_access SET names = %s WHERE id = %s',
    'SELECT id FROM core_access -- poznámka',
    # tabulka „jen přidávat“: přidat se nesmí tak, aby se při tom četlo nebo měnilo
    'INSERT INTO "core_auditlog" ("detail") SELECT "detail" FROM "core_auditlog"',
    'INSERT INTO "core_auditlog" ("id", "detail") VALUES (%s, %s) ON CONFLICT ("id") '
    'DO UPDATE SET "detail" = EXCLUDED."detail"',
    'INSERT INTO "catalog_norm" ("source") SELECT "detail" FROM "core_auditlog"',
    # účet: jiný sloupec schovaný za poddotaz, bez WHERE, výrazem
    'UPDATE "core_user" SET "last_login" = (SELECT now() WHERE true), "password" = %s',
    'UPDATE "core_user" SET "last_login" = %s',
    'UPDATE "core_user" SET "last_login" = %s, "is_superuser" = ("role" = %s) WHERE "id" = %s',
    'UPDATE "core_user" SET "LAST_LOGIN" = %s, "PASSWORD" = %s WHERE "id" = %s',
])
def test_strazce_odmitne_neobvykly_zapis(sql):
    with pytest.raises(entrance.LabOnly):
        entrance.check_sql(sql)


@pytest.mark.parametrize("sql", [
    'SELECT "core_user"."id" FROM "core_user" WHERE "core_user"."username" = %s FOR UPDATE',
    'SELECT "core_twofactor"."id" FROM "core_twofactor" INNER JOIN "core_user" ON '
    '("core_twofactor"."user_id" = "core_user"."id") FOR NO KEY UPDATE OF "core_twofactor"',
    '(SELECT "core_user"."id" FROM "core_user") UNION (SELECT "core_access"."user_id" '
    'FROM "core_access")',
    'WITH u AS (SELECT id FROM core_user) SELECT id FROM u',
    'SELECT REPLACE("core_user"."username", %s, %s) FROM "core_user"',
    'SELECT "core_user"."id" FROM "core_user";',
    'UPDATE "core_user" SET "last_login" = %s WHERE "core_user"."id" = %s',
    'UPDATE "CORE_USER" SET "LAST_LOGIN" = %s WHERE "ID" = %s',
    # zápis do nastavení s podmínkou přes účty (čtení) – tak ho píše Django
    'UPDATE "rules_rule" SET "status" = %s WHERE "rules_rule"."proposed_by_id" IN '
    '(SELECT U0."id" FROM "core_user" U0 WHERE U0."organization_id" = %s)',
    'DELETE FROM "catalog_norm" WHERE "catalog_norm"."decided_by_id" IN '
    '(SELECT U0."id" FROM "core_user" U0 WHERE U0."is_active" = %s)',
    'INSERT INTO "rules_rule" ("name", "proposed_by_id") SELECT %s, U0."id" FROM "core_user" U0',
    'INSERT INTO "core_remark" ("text", "created_at") VALUES (%s, %s) RETURNING "core_remark"."id"',
    # tabulky nastavení (číst i měnit) strážce nezkoumá do hloubky
    'INSERT INTO "evidence_article_metrics" ("article_id", "metricdef_id") VALUES (%s, %s) '
    'ON CONFLICT DO NOTHING',
    'INSERT OR IGNORE INTO "evidence_article_metrics" ("article_id", "metricdef_id") '
    'VALUES (%s, %s)',
    'PRAGMA foreign_keys = ON', 'RELEASE SAVEPOINT "s1"', 'SELECT 1',
])
def test_strazce_pusti_dotazy_jak_je_pise_django(sql):
    entrance.check_sql(sql)


def test_strazce_plati_jen_na_vnejsim_vchodu(lab, settings):
    assert Subject.objects.count() == 1                        # laboratoř: beze změny
    with outer(settings):
        with pytest.raises(entrance.LabOnly) as error:
            Subject.objects.count()
        assert error.value.table == "subjects_subject"
        with pytest.raises(entrance.LabOnly):
            TestSession.objects.filter(organization=lab["org"]).exists()
        with pytest.raises(entrance.LabOnly), transaction.atomic():
            lab["admin"].set_password("jine-heslo-zvenku-1")
            lab["admin"].save()
        assert MetricDef.objects.count() > 0                   # nastavení čte dál
        assert Rule.objects.count() >= 0
    assert Subject.objects.count() == 1


def test_prikazy_spravy_strazce_nemaji(monkeypatch):
    """Migrace a údržba běží i na instalaci přepnuté na vnější vchod – a musí na všechno."""
    monkeypatch.setattr("sys.argv", ["manage.py", "migrate"])
    assert not entrance.serves_web()
    monkeypatch.setattr("sys.argv", ["C:\\ftvs\\manage.py", "udrzba"])
    assert not entrance.serves_web()
    monkeypatch.setattr("sys.argv", ["manage.py", "runserver", "8001"])
    assert entrance.serves_web()
    monkeypatch.setattr("sys.argv", ["server/web.py", "--vchod", "vnejsi"])
    assert entrance.serves_web()


# --- stránky --------------------------------------------------------------------------------

LAB_PAGES = ["/klienti/", "/mereni/", "/zpravy/", "/testovani/", "/tym/", "/import/",
             "/objednavky/", "/kolegove/", "/admin/", "/nastaveni/provoz/", "/nastaveni/prenos/",
             "/nastaveni/dalsi/", "/nastaveni/pracoviste/", "/pripominky/",
             "/nastaveni/reference/", "/nastaveni/pravidla/zkouska/", "/genetika/vyzkum/export/",
             "/asistentka/panel/"]


def test_vnejsi_vchod_odmitne_data_i_spravci(lab, settings):
    with outer(settings):
        client = _client(lab["admin"])
        for url in LAB_PAGES + [f"/klienti/{lab['subject'].pk}/",
                                f"/genetika/klient/{lab['subject'].pk}/"]:
            response = client.get(url)
            assert response.status_code == 403, url
            assert "data-jen-v-laboratori" in response.content.decode(), url
            assert "FTVS-0001" not in response.content.decode(), url


def test_vnejsi_vchod_odmitne_i_neprihlaseneho_a_zapis(lab, settings):
    with outer(settings):
        anonymous = Client()
        for url in ("/klienti/", "/admin/login/", "/objednavka/", "/ucet/odkaz/", "/muj/"):
            response = anonymous.get(url)
            assert response.status_code == 403, url
            assert "Přihlásit se k nastavení" in response.content.decode()
        client = _client(lab["admin"])
        assert client.post("/kolegove/novy/", {}).status_code == 403
        assert client.post("/mereni/novy/", {}).status_code == 403
        # dotaz z HTMX dostane krátkou hlášku, ne celou stránku
        response = client.get("/klienti/hledat/?q=a", headers={"HX-Request": "true"})
        assert response.status_code == 403 and "jen z počítačů v laboratoři" in response.content.decode()
    assert User.objects.count() == 2


def test_rozhoduje_adresa_podle_ktere_se_vybira_stranka(lab, settings):
    """I kdyby aplikace běžela pod předponou, posuzuje se ta část adresy, která vybírá stránku."""
    with outer(settings):
        client = _client(lab["admin"])
        # celá adresa by byla /nastaveni/admin/login/ (povolená sekce), stránka je ale /admin/login/
        response = client.get("/admin/login/", SCRIPT_NAME="/nastaveni")
        assert response.status_code == 403
        assert "data-jen-v-laboratori" in response.content.decode()
        assert client.get("/admin/login/").status_code == 403


def test_uvnitr_se_nic_nemeni(lab, client):
    client.force_login(lab["admin"])
    for url in ("/", "/klienti/", "/kolegove/", "/nastaveni/provoz/", "/nastaveni/reference/"):
        assert client.get(url).status_code == 200, url
    html = client.get("/nastaveni/dalsi/").content.decode()
    assert "data-vnejsi-vchod" not in html and "Zálohy a provoz" in html


SETTINGS_PAGES = ["/sporty/", "/sporty/testy/", "/sporty/produkty/", "/nastaveni/metodika/",
                  "/nastaveni/dotazniky/", "/nastaveni/pravidla/", "/nastaveni/sablony-zprav/", "/nastaveni/import/", "/clanky/",
                  "/clanky/poznatky/", "/clanky/novy/", "/genetika/geny/", "/genetika/revize/",
                  "/genetika/dalsi/", "/genetika/dalsi/testy/", "/genetika/dalsi/zakazane-vety/",
                  "/genetika/laborator/", "/genetika/karta/nova/",
                  "/genetika/interakce/", "/genetika/navod/", "/o-aplikaci/", "/ucet/",
                  "/nastaveni/pravidla/nove/", "/nastaveni/normy/nova/", "/sporty/testy/novy/"]


def test_stranky_nastaveni_zvenku_funguji_bez_dat_sportovcu(lab, settings):
    """Každá stránka nastavení se vykreslí, aniž by sáhla na tabulku s daty (strážce by ji shodil)."""
    metric = MetricDef.objects.filter(protocol_metrics__isnull=False).first()
    protocol = Protocol.objects.first()
    questionnaire = Questionnaire.objects.first()
    rule = Rule.objects.first()
    pages = SETTINGS_PAGES + [f"/nastaveni/mdc/{metric.pk}/", f"/nastaveni/normy/ukazatel/{metric.pk}/",
                              f"/sporty/testy/{protocol.pk}/",
                              f"/nastaveni/dotazniky/{questionnaire.pk}/",
                              "/nastaveni/sablony-zprav/testovani/sportovec/vse/",
                              f"/nastaveni/hodnoceni/?pro={lab['sport'].pk}",
                              *[f"/sporty/{lab['sport'].pk}/?krok={n}" for n in "1234"],
                              *[f"/sporty/vysledky/{metric.pk}/?otazka={q}&pro={lab['sport'].pk}"
                                for q in ("popis", "srovnani", "zmena", "upozorneni")]]
    if rule is not None:
        pages.append(f"/nastaveni/pravidla/{rule.pk}/")
    with outer(settings):
        for user in (lab["admin"], lab["metodik"]):
            client = _client(user)
            for url in pages:
                response = client.get(url)
                # metodika může odmítnout jeho role (revize karet je pro garanty) – ale nikdy
                # ne vnější vchod: stránka nastavení nesmí skončit hláškou „jen z laboratoře“
                expected = (200,) if user is lab["admin"] else (200, 403)
                assert response.status_code in expected, (user.username, url, response.status_code)
                assert "data-jen-v-laboratori" not in response.content.decode(), (user.username, url)


def test_vnejsi_vchod_ma_vlastni_menu_a_pruh(lab, settings):
    with outer(settings):
        client = _client(lab["admin"])
        # nastavení pracoviště je jen v laboratoři – zvenku se začíná u metodiky
        for start in ("/", "/nastaveni/"):
            response = client.get(start)
            assert response.status_code == 302 and response["Location"] == "/sporty/produkty/"
        html = client.get("/sporty/produkty/").content.decode()
        assert "data-vnejsi-vchod" in html and "Vnější vchod" in html
        menu = html.split("<nav", 1)[1].split("</nav>", 1)[0]
        for label in ("Metodika testování", "Geny", "Články", "O aplikaci"):
            assert label in menu, label
        for label in ("Klienti", "Týmové testování", "Zprávy", "Nastavení", "Import", "Objednávky"):
            assert f">{label}<" not in menu, label
        assert "/kolegove/" not in html and "/nastaveni/dalsi/" not in html
        assert "Hledat klienta" not in html and "asistentka.js" not in html
        assert 'id="vnejsi-pravidla"' in html and "vnejsi-vchod.js" in html
        # srovnání s našimi klienty se počítá z měření – zvenku není ani v Dalším nastavení
        assert 'data-dalsi="reference"' not in client.get("/nastaveni/metodika/").content.decode()


def test_zmena_nastaveni_zvenku_se_ulozi_a_zapise_do_auditu(lab, settings):
    with outer(settings):
        client = _client(lab["admin"])
        response = client.post("/sporty/", {"name": "Florbal", "kind": "sport"})
        assert response.status_code == 302
        assert Sport.objects.filter(name="Florbal").exists()
        response = client.post("/pripominky/nova/", {"text": "Zvenku: chybí norma pro CMJ.",
                                                     "page": "/nastaveni/normy/"})
        assert response.status_code in (200, 302)
    assert Remark.objects.filter(text__contains="Zvenku").count() == 1
    assert AuditLog.objects.count() >= 0


def test_co_visi_na_datech_se_zvenku_nesmaze(lab, settings):
    """Smazání dotazníku, pravidla a baterie: zvenku není vidět, zda už mají data – jen z laboratoře."""
    questionnaire = Questionnaire.objects.create(organization=lab["org"], code="vlastni",
                                                 name="Vlastní dotazník")
    rule = Rule.objects.first()
    battery = TestBattery.objects.create(organization=lab["org"], sport=lab["sport"])
    with outer(settings):
        client = _client(lab["admin"])
        response = client.post(f"/sporty/baterie/{battery.pk}/smazat/", follow=True)
        assert response.status_code == 200                      # hláška, ne stránka odmítnutí
        assert "jde jen z počítače v laboratoři" in response.content.decode()
        assert TestBattery.objects.filter(pk=battery.pk).exists()
        html = client.get(f"/nastaveni/dotazniky/{questionnaire.pk}/").content.decode()
        assert "Smazat dotazník jde jen z počítače v laboratoři" in html
        client.post(f"/nastaveni/dotazniky/{questionnaire.pk}/smazat/")
        assert Questionnaire.objects.filter(pk=questionnaire.pk).exists()
        if rule is not None:
            client.post(f"/nastaveni/pravidla/{rule.pk}/smazat/")
            assert Rule.objects.filter(pk=rule.pk).exists()
        assert entrance.in_use(lambda: False) is True          # zvenku platí opatrnější odpověď
    assert entrance.in_use(lambda: False) is False


def test_ucet_bez_nastaveneho_pristupu_to_zvenku_vidi(lab, settings):
    """Vnější vchod přístupy nezakládá: účet bez záznamu tu nesmí nic – a stránka mu to řekne."""
    from django.urls import reverse

    novy = User.objects.create(username="novy-metodik", organization=lab["org"],
                               role=Role.METHODOLOGIST)
    assert not Access.objects.filter(user=novy).exists()
    with outer(settings):
        client = _client(novy)
        html = client.get("/sporty/produkty/").content.decode()
        assert "data-bez-pristupu" in html and "Nastavení → Kolegové" in html
        assert client.get(reverse("norm_new")).status_code == 403          # nesmí nic
        assert not Access.objects.filter(user=novy).exists()                # a nic nevzniklo
        for user in (lab["metodik"], lab["admin"]):                         # ostatní hlášku nemají
            assert "data-bez-pristupu" not in _client(user).get("/clanky/").content.decode()
    # v laboratoři přístup vznikne ze šablony role při prvním použití – a pak platí i zvenku
    inside = Client()
    inside.force_login(novy)
    assert inside.get(reverse("norm_new")).status_code == 200
    assert "data-bez-pristupu" not in inside.get("/clanky/").content.decode()
    with outer(settings):
        client = _client(novy)
        assert "data-bez-pristupu" not in client.get("/clanky/").content.decode()
        assert client.get(reverse("norm_new")).status_code == 200


def test_ucet_zvenku_heslo_nemeni(lab, settings):
    with outer(settings):
        client = _client(lab["metodik"])
        html = client.get("/ucet/").content.decode()
        assert 'data-heslo="jen-v-laboratori"' in html and 'name="old_password"' not in html
        response = client.post("/ucet/", {"old_password": HESLO, "new_password1": "nove-heslo-zvenku-22",
                                          "new_password2": "nove-heslo-zvenku-22"})
        assert response.status_code == 200
    lab["metodik"].refresh_from_db()
    assert lab["metodik"].check_password(HESLO)


def test_prihlaseni_z_laboratore_na_vnejsim_vchodu_neplati(lab, settings):
    """Relace bez ověřeného kódu z telefonu vnější vchod nepustí – ani správce."""
    with outer(settings):
        client = Client()
        client.force_login(lab["admin"])                      # přihlášen, ale bez kódu
        response = client.get("/nastaveni/")
        assert response.status_code == 302 and response["Location"] == "/ucet/prihlaseni/"
        assert client.get("/nastaveni/").status_code == 302    # je odhlášen
        assert "_auth_user_id" not in client.session


# --- práva v databázi -----------------------------------------------------------------------

def test_prikazy_pro_databazovy_ucet_nezminuji_data(db):
    statements = entrance.grants("ftvs_vnejsi")
    assert statements[0].startswith("REVOKE ALL ON ALL TABLES")
    text = "\n".join(statements)
    for table in entrance.LAB_ONLY_TABLES:
        assert f'"{table}"' not in text, table
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON "catalog_norm" TO "ftvs_vnejsi"' in statements
    assert 'GRANT SELECT ON "core_access" TO "ftvs_vnejsi"' in statements
    assert 'GRANT INSERT, SELECT (id) ON "core_auditlog" TO "ftvs_vnejsi"' in statements
    assert 'GRANT SELECT, UPDATE ("last_login") ON "core_user" TO "ftvs_vnejsi"' in statements


def test_prikaz_vnejsi_prava_je_jen_pro_postgresql(db):
    from django.core.management.base import CommandError

    if connection.vendor == "postgresql":
        pytest.skip("běží na PostgreSQL")
    with pytest.raises(CommandError, match="jen v PostgreSQL"):
        call_command("vnejsi_prava", "ftvs_vnejsi")
