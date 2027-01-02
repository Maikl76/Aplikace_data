"""
Dva vchody jednoho serveru (docs/server.md).

Vnitřní vchod – počítače v laboratoři – je celá aplikace. Vnější vchod – internet – pouští
jen přihlášení a nastavení: Metodiku testování, genové karty a články. Klienti, měření,
zprávy, genetické výsledky, zálohy ani účty kolegů z něj dostupné nejsou, a to žádnému
účtu včetně správce.

Vnější vchod je samostatný proces téže aplikace spuštěný s OUTER_ENTRANCE=True. Hlídá se
na třech místech, aby jedna chyba nestačila:

1. adresy – co není na seznamu povolených, vnější vchod odmítne (EntranceMiddleware),
2. dotazy – tabulky mimo seznam povolených se z něj nedají číst ani měnit (strážce dotazů;
   platí i pro úlohy na pozadí),
3. databáze – na serveru s PostgreSQL se vnější vchod připojuje účtem, který na tabulky
   s daty klientů nemá žádná práva (příkaz vnejsi_prava).

Seznamy platí obráceně, než je zvykem: vyjmenované je to, co vnější vchod smí. Nová stránka
i nová tabulka je tak zvenku nedostupná, dokud ji sem někdo vědomě nezapíše – test
tests/test_vchody.py hlídá, že je každá tabulka zařazená.
"""

import re
import sys

from django.conf import settings
from django.core.exceptions import PermissionDenied

LAB_ONLY_TEXT = ("Tato část je dostupná jen z počítačů v laboratoři. Z internetu se dá "
                 "upravovat jen nastavení: Metodika testování, genové karty a články.")


def is_outer() -> bool:
    """Běží tenhle proces jako vnější vchod (z internetu)?"""
    return bool(settings.OUTER_ENTRANCE)


def has_outer() -> bool:
    """Ví tahle instalace o vnějším vchodu? (vnější vchod sám, nebo vnitřní s jeho adresou)"""
    return is_outer() or bool(settings.OUTER_URL)


class LabOnly(PermissionDenied):
    """Pokus vnějšího vchodu sáhnout na data, která patří jen do laboratoře."""

    def __init__(self, table: str = ""):
        self.table = table
        super().__init__(LAB_ONLY_TEXT)


# --- 1. adresy --------------------------------------------------------------------------

# Co vnější vchod pouští. Všechno ostatní – klienti, měření, zprávy, import, objednávky,
# portál klienta a trenéra, účty kolegů, administrace – je jen pro laboratoř.
ALLOWED_PATHS = (
    r"^/$",                              # úvodní adresa vede na Metodiku testování
    r"^/static/",
    r"^/zdravi/$",                       # kontrola, že vchod běží (hlídač serveru)
    r"^/o-aplikaci/",                    # nápověda
    r"^/ucet/$",                         # Můj účet
    r"^/ucet/prihlaseni/$",
    r"^/ucet/odhlaseni/$",
    r"^/ucet/overeni/",                  # kód z telefonu při přihlášení
    r"^/ucet/dvoufaktor/",               # nastavení kódu z telefonu
    r"^/nastaveni/",                     # Nastavení a Metodika testování
    r"^/sporty/",                        # sporty, balíčky, testy
    r"^/clanky/",                        # knihovna článků a poznatky
    r"^/genetika/",                      # genové karty, revize, oblasti
    r"^/pripominky/nova/$",              # připomínka k aplikaci
)

# Uvnitř povolených sekcí: části, které pracují s daty klientů nebo se serverem samotným.
LAB_ONLY_PATHS = (
    r"^/nastaveni/provoz/",              # provoz, zálohy, klíče
    r"^/nastaveni/prenos/",              # balíčky nastavení a kopie aplikace
    r"^/nastaveni/(pracoviste|dalsi|historie)/",   # pracoviště, týmy, kdo co dělal
    r"^/nastaveni/mdc/\d+/z-dat/",       # odhad MDC z vlastních měření
    r"^/nastaveni/pravidla/(\d+/)?zkouska/",   # zkouška pravidla na skutečných testovacích dnech
    r"^/nastaveni/reference/",           # interní reference se počítají z vlastních měření
    r"^/sporty/\d+/smazat/",             # smazání zaměření se týká jeho klientů
    r"^/nastaveni/sablony-zprav/.+/nahled/",   # náhled šablony na zprávě klienta
    r"^/sporty/testy/z-exportu/",        # export z přístroje nese hodnoty klientů
    r"^/genetika/klienti/",              # kdo má genetické vyšetření
    r"^/genetika/(klient|sportovec)/",   # genetické výsledky klientů (i starší adresa)
    r"^/genetika/vyzkum/",               # výzkumný export
)

_ALLOWED = tuple(re.compile(p) for p in ALLOWED_PATHS)
_LAB_ONLY = tuple(re.compile(p) for p in LAB_ONLY_PATHS)


def path_allowed(path: str) -> bool:
    """Smí vnější vchod tuhle adresu vůbec obsloužit?"""
    return (any(p.match(path) for p in _ALLOWED)
            and not any(p.match(path) for p in _LAB_ONLY))


def lab(compute, default=None):
    """
    Hodnota počítaná z dat klientů (počty, náhledy na skutečných měřeních): v laboratoři
    se spočítá, vnější vchod dostane náhradu a stránka nastavení funguje dál bez ní.
    """
    return default if is_outer() else compute()


LAB_ONLY_DELETE = ("jde jen z počítače v laboratoři – odsud není vidět, zda už na tom "
                   "nevisí data klientů.")


LAB_ONLY_ACCESS = "jde jen z počítače v laboratoři – přístupy kolegů se z internetu nemění."


def in_use(check) -> bool:
    """
    Visí už na nastavení data klientů (vyplnění, nálezy, výsledky)? V laboratoři se to
    zjistí; vnější vchod to zjistit nemůže, a tak platí opatrnější odpověď: ano. Co se
    smí jen s nepoužitým záznamem (smazat, změnit jeho podstatu), jde proto jen z laboratoře.
    """
    return True if is_outer() else bool(check())


def url_visible(url: str) -> bool:
    """Má se odkaz na adresu ukázat? Uvnitř vždy, zvenku jen na povolené adresy."""
    return not is_outer() or path_allowed(url.split("?", 1)[0].split("#", 1)[0])


# --- 2. tabulky -------------------------------------------------------------------------

READ, WRITE, INSERT = "číst", "měnit", "přidávat"

# Co smí vnější vchod v databázi. READ = jen číst, WRITE = číst i měnit, INSERT = jen
# přidat řádek (nic nepřečte ani nezmění), n‑tice = číst a měnit jen vyjmenované sloupce.
OUTER_TABLES = {
    # přihlášení: účty a přístupy jen ke čtení (zapisuje se jen čas posledního přihlášení)
    "core_user": ("last_login",),
    "core_user_groups": READ,
    "core_user_user_permissions": READ,
    "auth_group": READ,
    "auth_group_permissions": READ,
    "auth_permission": READ,
    "django_content_type": READ,
    "core_organization": READ,
    "core_access": READ,
    "core_access_sports": READ,
    "core_access_teams": READ,
    "core_access_client_products": READ,
    "core_twofactor": WRITE,             # kód z telefonu: poslední použitý krok, chybné pokusy
    "core_outersession": WRITE,          # přihlášení vnějšího vchodu (vlastní, ne laboratorní)
    "axes_accessattempt": WRITE,         # zámek po špatných heslech
    "axes_accessattemptexpiration": WRITE,
    "axes_accessfailurelog": WRITE,
    "axes_accesslog": WRITE,
    "core_auditlog": INSERT,             # záznam, kdo co změnil – zvenku jen přibývá
    "core_remark": INSERT,               # připomínka k aplikaci
    # sporty a zaměření se upravují v Metodice; týmy jen jako číselník
    "subjects_sport": WRITE,
    "subjects_team": READ,
    # Metodika testování
    "catalog_ability": WRITE,
    "catalog_batteryitem": WRITE,
    "catalog_changethreshold": WRITE,
    "catalog_demandindicator": WRITE,
    "catalog_deviceformat": WRITE,
    "catalog_importcolumn": WRITE,
    "catalog_importprofile": WRITE,
    "catalog_metricdef": WRITE,
    "catalog_norm": WRITE,
    "catalog_protocol": WRITE,
    "catalog_protocolmetric": WRITE,
    "catalog_question": WRITE,
    "catalog_questionnaire": WRITE,
    "catalog_referencerule": READ,       # pravidla interních referencí se mění v laboratoři
    "catalog_sportdemand": WRITE,
    "catalog_testbattery": WRITE,
    "catalog_testkind": WRITE,           # produkty
    "catalog_testkind_protocols": WRITE,  # testy v produktech (produkt = výběr testů)
    "catalog_thresholdsearch": WRITE,
    "catalog_sportfill": WRITE,          # Doplnit návrhy z knihovny (Hodnocení sportu)
    "rules_rule": WRITE,
    "rules_rulearticle": WRITE,
    "rules_rulesuggestionrun": WRITE,
    "reports_reportstyle": WRITE,        # pokyny pro model
    "reports_reporttemplate": WRITE,     # šablony zpráv
    "reports_aimodel": READ,             # který jazykový model se používá
    # články a poznatky
    "evidence_article": WRITE,
    "evidence_article_metrics": WRITE,
    "evidence_article_protocols": WRITE,
    "evidence_article_sports": WRITE,
    "evidence_insight": WRITE,
    "evidence_insightrun": WRITE,
    "evidence_justification": WRITE,     # zdůvodnění metodiky z článků
    # genové karty (znalosti, ne výsledky klientů)
    "genetics_cardevidence": WRITE,
    "genetics_cardrevision": WRITE,
    "genetics_cardsource": WRITE,
    "genetics_contextscenario": WRITE,
    "genetics_domain": WRITE,
    "genetics_domain_card_editors": WRITE,
    "genetics_domain_guarantors": WRITE,
    "genetics_domain_metrics": WRITE,
    "genetics_forbiddenstatement": WRITE,
    "genetics_genecard": WRITE,
    "genetics_geneinteraction": WRITE,
    "genetics_genepanel": WRITE,
    "genetics_genevariant": WRITE,
    "genetics_genotypetext": WRITE,
    "genetics_panelitem": WRITE,
    "genetics_recommendation": WRITE,
    "genetics_reviewproposal": WRITE,
    "genetics_scenariotext": WRITE,
}

# Co vnější vchod nesmí vůbec. Vyjmenované proto, aby se u nové tabulky muselo rozhodnout.
LAB_ONLY_TABLES = frozenset({
    # klienti: identita, souhlasy, cíle, zástupci, sdílení, pozvánky
    "subjects_subject", "subjects_subject_products", "subjects_subjectidentity",
    "subjects_subjectexternalid",
    "subjects_consent", "subjects_goal", "subjects_guardian", "subjects_retestreminder",
    "subjects_sharing", "subjects_accountinvitation",
    # měření a import
    "measurements_testsession", "measurements_testsession_products",
    "measurements_protocolrun", "measurements_trial",
    "measurements_measurement", "measurements_rawfile", "measurements_questionnaireresponse",
    "measurements_answer", "measurements_stage",
    "ingest_importbatch", "ingest_stagedmeasurement", "ingest_watchedfile",
    # nálezy, zprávy a jejich předání
    "rules_finding",
    "reports_report", "reports_reportdelivery", "reports_reportseries",
    "reports_recommendationreview", "reports_teamreport", "reports_teamreport_subjects",
    "reports_modeltrial",
    # texty uložené pro další zprávy: píší se a vkládají u zprávy, zvenku k nim nic nevede
    "reports_savedtext",
    # vyšetření, objednávky, genetické výsledky
    "external_externalexam",
    "booking_bookingrequest", "booking_bookingrequest_offers", "booking_participant",
    "booking_slot", "booking_offer", "booking_offer_protocols",
    "genetics_geneticclient", "genetics_geneticsample", "genetics_genotype",
    # provoz: přihlášení laboratoře, balíčky nastavení, administrace, dotazy asistentce
    "django_session", "django_admin_log", "catalog_settingstransfer",
    "assistant_assistantquestion",
})


def model_tables() -> set[str]:
    """Všechny tabulky modelů aplikace (i spojovací tabulky vazeb M:N)."""
    from django.apps import apps

    return {model._meta.db_table for model in apps.get_models(include_auto_created=True)}


def unclassified() -> set[str]:
    """Tabulky, o kterých se ještě nerozhodlo – zvenku jsou nedostupné, test na ně upozorní."""
    return model_tables() - set(OUTER_TABLES) - LAB_ONLY_TABLES


def protected_tables() -> set[str]:
    """Tabulky, na které vnější vchod nesmí: všechno, co není vyjmenované jako povolené."""
    return model_tables() - set(OUTER_TABLES)


# --- strážce dotazů -----------------------------------------------------------------------
#
# Počítá s dotazy, jaké píše Django. Co nepozná, to u hlídané tabulky ODMÍTNE: neobvyklý
# zápis (komentář, víc příkazů najednou, zápis uvnitř WITH, TRUNCATE, …) tak neprojde jen
# proto, že mu strážce nerozumí. Poslední slovo má stejně databáze (práva účtu vnějšího
# vchodu, viz níže) – strážce je pojistka, která chybu ukáže dřív a i na SQLite.

_WORD = r"[A-Za-z0-9_]"
_FIRST = re.compile(r"^[\s(]*([A-Za-z]+)")
_TARGET = re.compile(r'^\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+"?(' + _WORD + r'+)"?(?=[\s(]|$)',
                     re.IGNORECASE)
_WRITES = re.compile(r"\b(INSERT|UPDATE|DELETE|MERGE)\b", re.IGNORECASE)
_LOCK = re.compile(r"\bFOR\s+(NO\s+KEY\s+)?UPDATE\b", re.IGNORECASE)   # SELECT … FOR UPDATE čte
_ODD = re.compile(r";|--|/\*")
_SET = re.compile(r'^\s*UPDATE\s+"?' + _WORD + r'+"?\s+SET\s+(.*?)\s+WHERE\b',
                  re.IGNORECASE | re.DOTALL)
_ASSIGN = re.compile(r'\s*"?(' + _WORD + r'+)"?\s*=\s*[^=]+')
_names = None


def _table_names():
    """Vzor, který v dotazu najde jména tabulek aplikace (delší jméno má přednost)."""
    global _names
    if _names is None:
        tables = sorted(model_tables(), key=len, reverse=True)
        _names = re.compile(r"(?<!" + _WORD + r")(" + "|".join(map(re.escape, tables))
                            + r")(?!" + _WORD + r")", re.IGNORECASE)
    return _names


def _assigned(sql: str) -> set[str] | None:
    """Sloupce, které UPDATE mění; None, když to z dotazu nejde spolehlivě poznat."""
    clause = _SET.match(sql)
    if not clause or "(" in clause.group(1):
        return None                              # bez WHERE, s poddotazem nebo výrazem
    columns = set()
    for item in clause.group(1).split(","):
        column = _ASSIGN.fullmatch(item)
        if not column:
            return None
        columns.add(column.group(1).lower())
    return columns


def check_sql(sql) -> None:
    """Vyhodí LabOnly, když dotaz sahá na něco, co vnější vchod nesmí."""
    sql = sql if isinstance(sql, str) else str(sql)
    mentioned = {name.lower() for name in _table_names().findall(sql)}
    watched = sorted(t for t in mentioned if OUTER_TABLES.get(t) != WRITE)
    for table in watched:
        if table not in OUTER_TABLES:
            raise LabOnly(table)                 # data – zvenku ani číst
    if not watched:
        return                                   # jen tabulky nastavení (číst i měnit)
    # Zbývají tabulky „jen číst“, „jen přidávat“ a „jen vyjmenované sloupce“.
    text = sql.rstrip().removesuffix(";")
    first = _FIRST.match(text)
    kind = first.group(1).upper() if first else ""
    plain = _LOCK.sub(" ", text) if kind in ("SELECT", "WITH") else text
    writes = _WRITES.findall(plain)
    target = _TARGET.match(plain)
    if _ODD.search(text):
        raise LabOnly(watched[0])
    if kind in ("SELECT", "WITH") and not writes:
        written = ""                             # čistě čtení
    elif (kind in ("INSERT", "UPDATE", "DELETE") and target and len(writes) == 1
          and target.group(2).lower() in mentioned):
        written = target.group(2).lower()        # jeden zápis, cíl je tabulka hned za příkazem
    else:
        raise LabOnly(watched[0])
    for table in watched:
        level = OUTER_TABLES[table]
        if table != written:
            if level == INSERT:
                raise LabOnly(table)             # tabulka „jen přidávat“ se nesmí ani číst
            continue                             # ostatní se číst smějí
        if level == INSERT:                      # jen prosté přidání řádku
            allowed = kind == "INSERT" and not re.search(r"\bSELECT\b", plain, re.IGNORECASE)
        elif isinstance(level, tuple):           # jen vyjmenované sloupce
            columns = _assigned(plain) if kind == "UPDATE" else None
            allowed = bool(columns) and columns <= set(level)
        else:
            allowed = False                      # „jen číst“
        if not allowed:
            raise LabOnly(table)


def guard(execute, sql, params, many, context):
    """Obálka každého dotazu vnějšího vchodu (connection.execute_wrappers)."""
    if is_outer():
        check_sql(sql)
    return execute(sql, params, many, context)


def serves_web() -> bool:
    """
    Obsluhuje tenhle proces stránky? Příkazy správy (migrate, záloha, údržba) běží i na
    instalaci přepnuté na vnější vchod celé – a ty na všechny tabulky musí.
    """
    argv = sys.argv
    if len(argv) > 1 and argv[0].replace("\\", "/").endswith("manage.py"):
        return argv[1] == "runserver"
    return True


def install(connection) -> None:
    """Nasadí strážce na připojení k databázi (jednou)."""
    if guard not in connection.execute_wrappers:
        connection.execute_wrappers.append(guard)


def on_connection_created(sender, connection, **kwargs):
    """Každé nové připojení vnějšího vchodu dostane strážce – i ve vláknech úloh na pozadí."""
    if is_outer() and serves_web():
        install(connection)


# --- 3. práva v databázi ---------------------------------------------------------------

def grants(role: str) -> list[str]:
    """
    Příkazy pro PostgreSQL: účet vnějšího vchodu dostane práva jen na vyjmenované tabulky.
    Nejdřív se mu všechno odebere, takže po přidání tabulky stačí příkaz spustit znovu
    a na nic nezařazeného práva nezbydou.
    """
    from django.db import connection

    name = connection.ops.quote_name(role)
    quote = connection.ops.quote_name
    existing = model_tables()
    sql = [
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {name}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {name}",
        f"GRANT USAGE ON SCHEMA public TO {name}",
    ]
    for table, level in sorted(OUTER_TABLES.items()):
        if table not in existing:
            continue
        if level == WRITE:
            sql.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {quote(table)} TO {name}")
        elif level == READ:
            sql.append(f"GRANT SELECT ON {quote(table)} TO {name}")
        elif level == INSERT:
            # INSERT … RETURNING id potřebuje smět přečíst právě ten sloupec id
            sql.append(f"GRANT INSERT, SELECT (id) ON {quote(table)} TO {name}")
        else:
            columns = ", ".join(quote(column) for column in level)
            sql.append(f"GRANT SELECT, UPDATE ({columns}) ON {quote(table)} TO {name}")
    return sql


def sequence_grants(role: str, cursor) -> list[str]:
    """Práva na číselné řady tabulek, do kterých vnější vchod přidává řádky."""
    from django.db import connection

    name = connection.ops.quote_name(role)
    sql = []
    for table, level in sorted(OUTER_TABLES.items()):
        if level == READ or isinstance(level, tuple):
            continue
        # číselné řady sloupců tabulky (id); tabulka bez vlastního id žádnou nemá
        cursor.execute(
            "SELECT pg_get_serial_sequence(format('%%I', c.table_name), c.column_name) "
            "FROM information_schema.columns c "
            "WHERE c.table_schema = current_schema() AND c.table_name = %s "
            "AND (c.is_identity = 'YES' OR c.column_default LIKE 'nextval%%')", [table])
        for (sequence,) in cursor.fetchall():
            if sequence:
                sql.append(f"GRANT USAGE, SELECT ON SEQUENCE {sequence} TO {name}")
    return sql
