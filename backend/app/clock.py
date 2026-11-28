"""Orologio dell'applicazione.

Tutto il backend ragiona in UTC con datetime *aware*. La conversione al fuso
della famiglia (Europe/Rome) e' compito del client. I test sostituiscono la
dependency `get_now` per fissare l'istante corrente.
"""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def get_now() -> datetime:
    """Dependency FastAPI: istante corrente, sovrascrivibile nei test."""
    return utcnow()
