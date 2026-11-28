"""Lo scheduler dei promemoria: l'unico pezzo che guarda l'orologio vero.

A ogni giro genera anche i compiti ricorrenti del giorno, prima dei
promemoria: un compito appena generato con il promemoria gia' scaduto viene
cosi' trattato nello stesso giro.

Gira dentro il processo FastAPI (niente cron esterno), avviato e fermato dal
lifespan in app/main.py. Tutto cio' che decide *cosa* mandare sta in
app/reminders.py, che non sa nemmeno che esista uno scheduler.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.clock import utcnow
from app.config import Settings
from app.db import SessionLocal
from app.push import make_sender
from app.reminders import generate_recurring_tasks, run_due_reminders

log = logging.getLogger(__name__)

# Un giro ogni mezzo minuto: il promemoria parte entro 30 secondi dall'ora
# prevista, che per "alle 20:00 chiedete chi va" e' piu' che sufficiente, e
# costa una SELECT indicizzata.
TICK_SECONDS = 30
REMINDER_JOB_ID = "promemoria-compiti"


def start_scheduler(settings: Settings) -> BackgroundScheduler | None:
    """Avvia il controllo periodico dei promemoria, se ha senso farlo.

    Ritorna `None` (e non e' un errore) quando lo scheduler non deve girare:
    nei test, perche' il lifespan viene eseguito anche da TestClient e un
    thread che scrive sul database vero durante la suite non lo vuole nessuno;
    e senza chiavi VAPID, perche' non ci sarebbe nulla con cui firmare gli
    invii.
    """
    if settings.app_env == "test":
        log.info("scheduler dei promemoria non avviato: ambiente di test")
        return None
    if not settings.push_enabled:
        log.warning(
            "scheduler dei promemoria non avviato: chiavi VAPID mancanti "
            "(generarle con `python -m app.push keys`)"
        )
        return None

    send = make_sender(settings)

    def tick() -> None:
        with SessionLocal() as db:
            now = utcnow()
            generate_recurring_tasks(db, now, send)
            run_due_reminders(db, now, send)

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        tick,
        "interval",
        seconds=TICK_SECONDS,
        id=REMINDER_JOB_ID,
        # Dopo una pausa (deploy, sospensione) non recupera i giri persi uno a
        # uno, e due giri non si sovrappongono mai sullo stesso database.
        coalesce=True,
        max_instances=1,
    )
    scheduler.start()
    log.info("scheduler dei promemoria avviato: un giro ogni %s secondi", TICK_SECONDS)
    return scheduler
