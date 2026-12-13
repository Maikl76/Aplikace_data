"""Kde leží soubor s nastavením a klíči (.env)."""

from pathlib import Path

from django.conf import settings


def path() -> Path:
    """Na serveru mimo složku verze (FTVS_ENV_FILE), jinak .env ve složce aplikace."""
    return Path(settings.ENV_FILE) if settings.ENV_FILE else Path(settings.BASE_DIR) / ".env"
