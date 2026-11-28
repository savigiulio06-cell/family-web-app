"""Lo scheduler dei promemoria si avvia solo quando ha senso.

Qui non si prova *cosa* manda (e' tests/test_reminders.py): si prova quando
esiste e quando no. Il caso che conta davvero e' il primo, perche' il lifespan
gira anche sotto TestClient e un thread che scrive sul database di sviluppo
durante la suite sarebbe una sorpresa spiacevole.
"""

from app.config import Settings, get_settings
from app.scheduler import REMINDER_JOB_ID, TICK_SECONDS, start_scheduler
from tests.conftest import VAPID_PRIVATE, VAPID_PUBLIC, VAPID_SUBJECT


def impostazioni(app_env: str = "development", con_chiavi: bool = True) -> Settings:
    chiavi = (
        {
            "vapid_public_key": VAPID_PUBLIC,
            "vapid_private_key": VAPID_PRIVATE,
            "vapid_subject": VAPID_SUBJECT,
        }
        if con_chiavi
        else {}
    )
    return Settings(_env_file=None, app_env=app_env, database_url="sqlite://", **chiavi)


def test_in_ambiente_di_test_non_parte_niente():
    assert start_scheduler(impostazioni(app_env="test")) is None


def test_la_suite_gira_con_app_env_test():
    """E' la guardia del test qui sopra: se salta, il lifespan avvia lo scheduler vero."""
    assert get_settings().app_env == "test"


def test_senza_chiavi_vapid_non_parte_niente():
    assert start_scheduler(impostazioni(con_chiavi=False)) is None


def test_con_le_chiavi_registra_il_giro_dei_promemoria():
    scheduler = start_scheduler(impostazioni())
    assert scheduler is not None
    try:
        job = scheduler.get_job(REMINDER_JOB_ID)
        assert job is not None
        assert job.trigger.interval.total_seconds() == TICK_SECONDS
        # Due giri non devono mai sovrapporsi sullo stesso database.
        assert job.max_instances == 1
        assert job.coalesce is True
    finally:
        scheduler.shutdown(wait=False)
    assert not scheduler.running
