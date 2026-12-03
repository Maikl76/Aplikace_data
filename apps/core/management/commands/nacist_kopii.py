"""
Načte do lokální verze kopii celé aplikace z PythonAnywhere (zkušební provoz).

    python manage.py nacist_kopii                 # poslední ftvs-kopie-*.zip ve Stažených souborech
    python manage.py nacist_kopii C:\\cesta\\ftvs-kopie-2026-12-01-1030.zip

Kopie se stahuje na PythonAnywhere: Nastavení → Přenos nastavení → Stáhnout
kopii celé aplikace. Lokální databáze, nahrané soubory a .env se nejdřív
zazálohují (zalohovat), pak se nahradí kopií a databáze se upraví na tuto verzi
aplikace. Pro Windows: nacist-z-pythonanywhere.bat. Podrobnosti apps/core/kopie.py.
"""

import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core import backup, kopie


class Command(BaseCommand):
    help = "Načte do lokální verze kopii celé aplikace z PythonAnywhere (zkušební provoz)."

    def add_arguments(self, parser):
        parser.add_argument("soubor", nargs="?",
                            help="Kopie (zip). Bez udání poslední ftvs-kopie-*.zip ve Stažených "
                                 "souborech nebo ve složce aplikace.")
        parser.add_argument("--ano", action="store_true", help="Neptat se na potvrzení.")

    def handle(self, *args, **options):
        path = Path(options["soubor"]) if options["soubor"] else kopie.find_copy()
        if path is None or not path.is_file():
            raise CommandError(
                "Kopii jsem nenašel. Na PythonAnywhere: Nastavení → Přenos nastavení → Stáhnout "
                "kopii celé aplikace; soubor ftvs-kopie-….zip nechte ve Stažených souborech "
                "(nebo ho přetáhněte myší na nacist-z-pythonanywhere.bat).")
        if reason := kopie.research_data_reason():
            raise CommandError(
                f"{reason} Nic jsem nezměnil.\n"
                "Nastavení, genetiku a články sem přeneste balíčkem – sportovce a měření nechá "
                "být: na PythonAnywhere Nastavení → Přenos nastavení → Stáhnout balíček, tady "
                "(po spustit.bat) Nastavení → Přenos nastavení → Nahrát a ukázat změny.\n"
                f"Stažený soubor {path} smažte – obsahuje šifrovací klíče.")
        try:
            database = backup.database_file()
        except backup.BackupError as exc:
            raise CommandError(f"{exc} Nic jsem nezměnil.") from exc

        with tempfile.TemporaryDirectory() as tmp:
            try:
                copy = kopie.open_copy(path, Path(tmp))
                kopie.check_versions(copy)
            except kopie.CopyError as exc:
                raise CommandError(f"{exc} Nic jsem nezměnil.") from exc
            meta = copy.meta
            self.stdout.write(f"Kopie: {path}")
            self.stdout.write(f"  z {meta.get('instance') or '?'}, vytvořená "
                              f"{str(meta.get('vytvoreno', '?'))[:16].replace('T', ' ')}")
            self.stdout.write("  obsahuje: " + ", ".join(
                f"{label} {n}" for label, n in (meta.get("pocty") or {}).items()))
            self.stdout.write("Všechno v této lokální verzi (databáze a nahrané soubory) se nahradí "
                              "kopií; přihlašovat se budete stejně jako na PythonAnywhere.")
            if not options["ano"]:
                answer = input("Pokračovat? Napište ano a Enter: ")
                if answer.strip().lower() not in ("ano", "a"):
                    self.stdout.write("Nic jsem nezměnil.")
                    return

            try:
                saved = backup.backup_sqlite(label="pred-kopii-z-pythonanywhere")
            except backup.BackupError as exc:
                raise CommandError(f"Záloha se nepovedla, nic jsem nezměnil: {exc}") from exc
            self.stdout.write(f"Záloha původního stavu: {saved.path}")
            models = kopie.local_models()
            try:
                files = kopie.install(copy, database=database,
                                      media_dir=Path(settings.MEDIA_ROOT),
                                      env_file=Path(settings.BASE_DIR) / ".env")
            except kopie.CopyError as exc:
                raise CommandError(f"{exc} Původní stav je v záloze {saved.path}.") from exc

        try:
            call_command("migrate", verbosity=0)     # kopie může být ze starší verze
            kopie.after_install(models=models, meta=meta)
        except Exception as exc:  # databáze už je vyměněná – říct, kde je původní stav
            raise CommandError(f"Kopie je zapsaná, ale úprava databáze se nepovedla ({exc}). "
                               f"Původní stav je v záloze {saved.path}.") from exc
        with closing(connection.cursor()) as cursor:
            cursor.execute("PRAGMA integrity_check")
            result = cursor.fetchone()[0]
        if result != "ok":
            raise CommandError(f"Databáze po načtení hlásí chybu: {result[:200]}. "
                               f"Původní stav je v záloze {saved.path}.")
        try:
            path.unlink()
            removed = "Stažený soubor jsem smazal – obsahoval šifrovací klíče."
        except OSError:
            removed = f"Stažený soubor {path} smažte – obsahuje šifrovací klíče."
        self.stdout.write(self.style.SUCCESS(
            f"Hotovo: lokální verze je kopií PythonAnywhere (nahraných souborů {files})."))
        self.stdout.write(removed)
        self.stdout.write("Aplikaci spusťte souborem spustit.bat.")
