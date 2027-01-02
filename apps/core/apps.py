from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    verbose_name = "Jádro"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in
        from django.db.backends.signals import connection_created

        from . import colleagues, entrance, sqlite

        user_logged_in.connect(colleagues.give_workplace, dispatch_uid="ftvs_pracoviste_uctu")

        # Režim deníku SQLite podle místa databáze (WAL jen na místním disku).
        connection_created.connect(sqlite.on_connection_created,
                                   dispatch_uid="ftvs_sqlite_journal_mode")
        # Vnější vchod: každé připojení (i ve vláknech úloh na pozadí) dostane strážce,
        # který nepustí dotaz na data klientů.
        connection_created.connect(entrance.on_connection_created,
                                   dispatch_uid="ftvs_vnejsi_vchod_strazce")
