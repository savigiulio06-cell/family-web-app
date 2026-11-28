"""Lo schema OpenAPI e' pubblico in sviluppo e assente in produzione (Fase 5).

Gli endpoint sono protetti dal token del dispositivo gia' dalla Fase 3, ma
`/openapi.json` no: FastAPI lo serve a chiunque. Su un VPS esposto a internet
sarebbe l'elenco completo delle API regalato al primo che passa.
"""

import importlib

from fastapi.testclient import TestClient

# Il modulo, non l'oggetto `app`: qui serve poterlo ricaricare, e importare
# anche il nome `app` lo coprirebbe.
import app.main as main
from app.config import Settings, get_settings


def test_in_sviluppo_lo_schema_e_pubblicato():
    assert main.doc_urls(Settings(_env_file=None, app_env="development")) == {
        "docs_url": "/docs",
        "redoc_url": "/redoc",
        "openapi_url": "/openapi.json",
    }


def test_in_produzione_nessuna_rotta_di_documentazione():
    assert main.doc_urls(Settings(_env_file=None, app_env="production")) == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }


def test_la_suite_gira_con_lo_schema_acceso(monkeypatch):
    """Controprova: se questo fallisse, il 404 in produzione non direbbe nulla.

    Va ricostruita come la sua gemella qui sotto: l'app gia' importata a inizio
    modulo prende `APP_ENV` da qualunque `.env` reale stia sul disco della
    macchina che esegue la suite (in produzione, per design, e' proprio
    "production") — la contro-prova deve fissare esplicitamente "development",
    non fidarsi dell'ambiente circostante.
    """
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    try:
        in_sviluppo = importlib.reload(main)
        assert TestClient(in_sviluppo.app).get("/openapi.json").status_code == 200
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        importlib.reload(main)


def test_app_costruita_in_produzione_risponde_404(monkeypatch):
    """L'app vera, ricostruita con APP_ENV=production, non espone piu' niente.

    Serve ricostruirla davvero: le rotte della documentazione nascono con
    l'oggetto FastAPI, quindi non basta cambiare le impostazioni a runtime.
    Il TestClient si usa *senza* `with` di proposito, per non far partire il
    lifespan: in produzione avvierebbe lo scheduler dei promemoria.
    """
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        in_produzione = importlib.reload(main)
        client = TestClient(in_produzione.app)
        for percorso in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(percorso).status_code == 404, percorso
        # Il resto dell'app e' intatto: si e' tolta la documentazione, non le rotte.
        assert client.get("/health").json() == {"status": "ok"}
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        importlib.reload(main)
