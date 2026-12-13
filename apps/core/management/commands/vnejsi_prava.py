"""
Databázový účet vnějšího vchodu (PostgreSQL): práva jen na nastavení, žádná na data sportovců.

    python manage.py vnejsi_prava ftvs_vnejsi              # vypíše příkazy, nic nemění
    python manage.py vnejsi_prava ftvs_vnejsi --pouzit     # nastaví práva (znovu po každé aktualizaci)
    python manage.py vnejsi_prava ftvs_vnejsi --vytvorit   # založí účet (heslo z FTVS_OUTER_DB_PASSWORD)
    python manage.py vnejsi_prava ftvs_vnejsi --overit     # zkontroluje, co účet v databázi opravdu smí

Vnější vchod (apps/core/entrance.py) se k databázi připojuje tímhle účtem. Na tabulky
se sportovci, měřeními, zprávami a genetickými výsledky nedostane žádné právo, takže je
nevydá ani při chybě v aplikaci. Spouští se účtem vlastníka databáze (vnitřní vchod).
Seznam tabulek je v apps/core/entrance.py; co tam není vyjmenované, je zakázané.
"""

import os

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction

from apps.core import entrance

PASSWORD_ENV = "FTVS_OUTER_DB_PASSWORD"
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE")


def expected(level) -> set[str]:
    """Jaká práva na celou tabulku má účet podle zařazení mít."""
    if level == entrance.WRITE:
        return set(PRIVILEGES)
    if level == entrance.READ or isinstance(level, tuple):
        return {"SELECT"}
    if level == entrance.INSERT:
        return {"INSERT"}
    return set()


def actual(cursor, role: str, table: str) -> set[str]:
    cursor.execute(
        "SELECT " + ", ".join("has_table_privilege(%s, %s, %s)" for _ in PRIVILEGES),
        [value for privilege in PRIVILEGES for value in (role, f'"{table}"', privilege)])
    return {privilege for privilege, held in zip(PRIVILEGES, cursor.fetchone(), strict=True)
            if held}


def problems(role: str) -> list[str]:
    """Kde se skutečná práva účtu v databázi liší od zařazení tabulek (prázdné = v pořádku)."""
    found = []
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls "
                       "FROM pg_roles WHERE rolname = %s", [role])
        row = cursor.fetchone()
        if row is None:
            return [f"účet {role} v databázi neexistuje"]
        if any(row):
            found.append(f"účet {role} má správcovská práva databáze (superuser, createrole, "
                         "createdb nebo bypassrls) – musí být obyčejný")
        cursor.execute("SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid "
                       "JOIN pg_roles u ON u.oid = m.member WHERE u.rolname = %s", [role])
        if (groups := [name for (name,) in cursor.fetchall()]):
            found.append(f"účet {role} je členem dalších účtů ({', '.join(groups)}) a dědí "
                         "jejich práva")
        for table in sorted(entrance.model_tables()):
            want = expected(entrance.OUTER_TABLES.get(table))
            have = actual(cursor, role, table)
            if have - want:
                found.append(f"{table}: má navíc {', '.join(sorted(have - want))}")
            if want - have:
                found.append(f"{table}: chybí {', '.join(sorted(want - have))}")
            if not want:
                cursor.execute("SELECT has_any_column_privilege(%s, %s, 'SELECT')",
                               [role, f'"{table}"'])
                if cursor.fetchone()[0]:
                    found.append(f"{table}: smí číst některé sloupce")
    return found


class Command(BaseCommand):
    help = "Práva databázového účtu vnějšího vchodu (PostgreSQL): vypsat, nastavit, ověřit."

    def add_arguments(self, parser):
        parser.add_argument("role", help="Jméno databázového účtu vnějšího vchodu.")
        parser.add_argument("--pouzit", action="store_true", help="Práva v databázi nastavit.")
        parser.add_argument("--vytvorit", action="store_true",
                            help=f"Účet založit, pokud není (heslo z proměnné {PASSWORD_ENV}).")
        parser.add_argument("--overit", action="store_true",
                            help="Zkontrolovat skutečná práva účtu; při rozdílu skončí chybou.")

    def handle(self, *args, **options):
        role = options["role"].strip()
        if connection.vendor != "postgresql":
            raise CommandError(
                "Účet vnějšího vchodu se nastavuje jen v PostgreSQL. Na SQLite vnější vchod "
                "hlídá strážce dotazů v aplikaci (apps/core/entrance.py).")
        if not role.replace("_", "").isalnum() or not role[0].isalpha():
            raise CommandError("Jméno účtu smí mít jen písmena, číslice a podtržítko.")
        if options["vytvorit"]:
            self._create(role)
        with connection.cursor() as cursor:
            statements = entrance.grants(role) + entrance.sequence_grants(role, cursor)
        if options["pouzit"]:
            with transaction.atomic(), connection.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)
            self.stdout.write(f"Práva účtu {role} nastavena ({len(statements)} příkazů).")
        elif not options["overit"] and not options["vytvorit"]:
            for statement in statements:
                self.stdout.write(statement + ";")
        if options["overit"] or options["pouzit"]:
            found = problems(role)
            if found:
                raise CommandError("Práva účtu " + role + " nesedí:\n  " + "\n  ".join(found))
            lab = len(entrance.protected_tables())
            self.stdout.write(f"Ověřeno: účet {role} smí jen na {len(entrance.OUTER_TABLES)} "
                              f"tabulek nastavení; na {lab} tabulek s daty nemá žádné právo.")

    def _create(self, role: str) -> None:
        from psycopg import sql

        password = os.environ.get(PASSWORD_ENV, "")
        if len(password) < 16:
            raise CommandError(f"Heslo účtu dejte do proměnné {PASSWORD_ENV} (aspoň 16 znaků).")
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            exists = cursor.fetchone() is not None
            statement = sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                                "NOINHERIT PASSWORD {}").format(
                sql.SQL("ALTER" if exists else "CREATE"), sql.Identifier(role),
                sql.Literal(password))
            try:
                cursor.execute(statement)
            except DatabaseError as exc:
                raise CommandError(
                    f"Účet {role} se nepodařilo založit ({str(exc).splitlines()[0]}). Zakládat "
                    "účty smí správce databáze: instalace serveru to dělá sama, ručně to jde "
                    "v psql účtem postgres – CREATE ROLE … LOGIN PASSWORD '…'.") from exc
        self.stdout.write(f"Účet {role} {'už existoval – heslo nastaveno' if exists else 'založen'}.")
