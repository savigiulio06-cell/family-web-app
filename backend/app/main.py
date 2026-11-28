"""Dashboard Famiglia — entrypoint FastAPI.

Fase 1: modello dati e API REST (persone, voci di stato/impegno, board, compiti).
Fase 2: il frontend statico e' servito da qui, cosi' pagina e API stanno sulla
stessa origine (niente CORS) come accadra' sul VPS.
Fase 3: accesso via chiave monouso per dispositivo (docs/accesso.md).
Fase 4: notifiche push e promemoria dei compiti (docs/notifiche.md); lo
scheduler dei promemoria vive qui dentro, nel lifespan.
Fase 5: in produzione lo schema OpenAPI non viene pubblicato (docs/deploy.md).
Fase 7: le case di famiglia, prenotazioni e cambusa (docs/case.md); compiti
ricorrenti, generati dallo stesso scheduler dei promemoria.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import REPO_ROOT, Settings, get_settings
from app.routers import (
    auth,
    board,
    bookings,
    entries,
    houses,
    people,
    push,
    recurring_tasks,
    tasks,
    weekly_slots,
)
from app.scheduler import start_scheduler


def configure_logging() -> None:
    """Fa uscire i log dell'applicazione, non solo quelli di uvicorn.

    uvicorn configura i propri logger e lascia la radice senza handler: senza
    questa riga tutto cio' che `app.*` scrive sotto WARNING sparisce, e
    servirebbe a poco raccontare nei log perche' un promemoria non e' partito.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Accende e spegne lo scheduler dei promemoria insieme al server.

    Le impostazioni si leggono qui direttamente e non via dependency: il
    lifespan non e' una richiesta, quindi `dependency_overrides` non lo
    raggiunge. E' `start_scheduler` a decidere se c'e' qualcosa da avviare.
    """
    configure_logging()
    scheduler = start_scheduler(get_settings())
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


def doc_urls(settings: Settings) -> dict[str, str | None]:
    """Dove stanno /docs, /redoc e /openapi.json — o `None` per non pubblicarli.

    In produzione spariscono tutti e tre. Gli endpoint sono gia' protetti dal
    token del dispositivo, ma lo *schema* no: FastAPI lo espone senza
    autenticazione, e sarebbe la mappa completa del servizio regalata a
    chiunque passi. La scelta si fa qui, alla costruzione dell'app, e non per
    richiesta: le rotte della documentazione nascono insieme all'oggetto
    FastAPI, quindi `dependency_overrides` non le raggiunge.
    """
    if settings.app_env == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


app = FastAPI(
    title="Dashboard Famiglia",
    description="Coordinamento familiare: chi e' dove, chi fa cosa, chi e' libero.",
    version="0.6.0",
    lifespan=lifespan,
    **doc_urls(get_settings()),
)

app.include_router(auth.router)
app.include_router(people.router)
app.include_router(entries.router)
app.include_router(weekly_slots.router)
app.include_router(board.router)
app.include_router(tasks.router)
app.include_router(recurring_tasks.router)
app.include_router(push.router)
app.include_router(houses.router)
app.include_router(bookings.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Verifica che il servizio sia in piedi."""
    return {"status": "ok"}


# Il frontend statico va montato per ultimo: Starlette prova le route in ordine
# di registrazione, quindi /api/*, /health e /docs vincono su questo catch-all.
# html=True serve index.html su "/". In produzione /docs non e' registrata e
# finisce proprio qui: nessun file con quel nome, quindi 404.
app.mount(
    "/",
    StaticFiles(directory=REPO_ROOT / "frontend", html=True),
    name="frontend",
)
