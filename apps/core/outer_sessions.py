"""
Úložiště přihlášení vnějšího vchodu (SESSION_ENGINE při OUTER_ENTRANCE).

Stejné jako běžné databázové úložiště Djanga, jen ve vlastní tabulce core_outersession.
Vnější vchod tak nepotřebuje – a na serveru s PostgreSQL ani nemá – přístup k tabulce
přihlášení laboratoře.
"""

from django.contrib.sessions.backends.db import SessionStore as DatabaseStore


class SessionStore(DatabaseStore):
    @classmethod
    def get_model_class(cls):
        from .models import OuterSession

        return OuterSession
