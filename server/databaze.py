"""
Založení databáze v PostgreSQL při instalaci serveru (volá server/sprava.py instalovat).

Účtem správce databáze (postgres) založí databázi ftvs a dva obyčejné účty:
ftvs – vlastník databáze, připojuje se jím vnitřní vchod a aktualizace,
ftvs_vnejsi – vnější vchod; práva na tabulky mu potom nastaví „manage.py vnejsi_prava“
(jen nastavení, žádná data sportovců). Hesla přicházejí v proměnných prostředí, ať
nejsou vidět v seznamu procesů:
FTVS_PG_ADMIN_PASSWORD, FTVS_PG_OWNER_PASSWORD, FTVS_PG_OUTER_PASSWORD.
"""

import argparse
import os
import sys

DATABASE, OWNER, OUTER = "ftvs", "ftvs", "ftvs_vnejsi"


def statements(owner_password: str, outer_password: str, existing_roles: set,
               database_exists: bool) -> list:
    """Příkazy pro správce databáze; opakované spuštění jen nastaví hesla znovu."""
    from psycopg import sql

    plain = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
    result = []
    for role, password, extra in ((OWNER, owner_password, ""), (OUTER, outer_password, " NOINHERIT")):
        verb = "ALTER" if role in existing_roles else "CREATE"
        result.append(sql.SQL("{} ROLE {} {} PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(role), sql.SQL(plain + extra), sql.Literal(password)))
    if not database_exists:
        result.append(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8'").format(
            sql.Identifier(DATABASE), sql.Identifier(OWNER)))
    # vnější vchod se smí připojit, ale v databázi sám nic zakládat nesmí
    result.append(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
        sql.Identifier(DATABASE), sql.Identifier(OUTER)))
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Založí databázi a účty serveru v PostgreSQL.")
    parser.add_argument("--adresa", default="127.0.0.1")
    parser.add_argument("--port", default="5432")
    parser.add_argument("--spravce", default="postgres")
    args = parser.parse_args(argv)
    passwords = [os.environ.get(name, "") for name in
                 ("FTVS_PG_ADMIN_PASSWORD", "FTVS_PG_OWNER_PASSWORD", "FTVS_PG_OUTER_PASSWORD")]
    if not all(passwords):
        print("Chybí hesla v proměnných prostředí (spouští se z instalace serveru).",
              file=sys.stderr)
        return 2
    import psycopg

    try:
        with psycopg.connect(host=args.adresa, port=args.port, user=args.spravce,
                             password=passwords[0], dbname="postgres", autocommit=True) as conn:
            roles = {name for (name,) in conn.execute(
                "SELECT rolname FROM pg_roles WHERE rolname IN (%s, %s)", (OWNER, OUTER))}
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s",
                                  (DATABASE,)).fetchone() is not None
            for statement in statements(passwords[1], passwords[2], roles, exists):
                conn.execute(statement)
    except psycopg.Error as exc:
        print(f"PostgreSQL: {str(exc).splitlines()[0]}", file=sys.stderr)
        return 1
    print("Databáze a účty jsou připravené.")
    return 0


def _safe_output() -> None:
    """Výpis nesmí program shodit: znak, který okno nebo soubor neumí, se nahradí otazníkem."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):    # proud chybí nebo je nahrazený
            pass


if __name__ == "__main__":
    _safe_output()
    raise SystemExit(main())
