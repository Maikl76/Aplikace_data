from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    verbose_name = "Jádro"

    def ready(self):
        from django.db.backends.signals import connection_created
        from django.db.models.signals import post_delete, pre_delete

        from . import access, entrance, sqlite

        # Režim deníku SQLite podle místa databáze (WAL jen na místním disku).
        connection_created.connect(sqlite.on_connection_created,
                                   dispatch_uid="ftvs_sqlite_journal_mode")
        # Vnější vchod: každé připojení (i ve vláknech úloh na pozadí) dostane strážce,
        # který nepustí dotaz na data klientů.
        connection_created.connect(entrance.on_connection_created,
                                   dispatch_uid="ftvs_vnejsi_vchod_strazce")
        # Smazaný tým nesmí účtu omezenému na tenhle tým otevřít všechny klienty.
        pre_delete.connect(access.before_team_delete, sender="subjects.Team",
                           dispatch_uid="ftvs_smazany_tym_pred")
        post_delete.connect(access.after_team_delete, sender="subjects.Team",
                            dispatch_uid="ftvs_smazany_tym_po")
