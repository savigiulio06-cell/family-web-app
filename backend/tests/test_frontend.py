"""Il frontend statico e' montato su "/" ma non deve oscurare le API.

Il mount e' un catch-all: se finisse registrato prima dei router, /api/* e
/health smetterebbero di rispondere. Questi test lo impediscono.
"""

import json

from fastapi.testclient import TestClient


def test_la_home_serve_la_pagina(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Dashboard Famiglia" in response.text


def test_gli_asset_sono_raggiungibili(client: TestClient):
    assert client.get("/app.js").status_code == 200
    assert client.get("/style.css").status_code == 200


def test_le_api_hanno_la_precedenza_sul_mount(client: TestClient):
    assert client.get("/health").json() == {"status": "ok"}

    board = client.get("/api/board")
    assert board.status_code == 200
    assert "people" in board.json()


def test_la_pagina_della_chiave_e_nel_documento(client: TestClient):
    page = client.get("/").text
    assert "Primo accesso" in page
    assert 'id="key-form"' in page
    assert 'href="manifest.webmanifest"' in page


def test_i_compiti_si_creano_e_si_prendono_dalla_pagina(client: TestClient):
    page = client.get("/").text
    assert 'id="task-form"' in page
    assert 'id="task-remind"' in page


def test_il_service_worker_e_servito(client: TestClient):
    """Senza questo file le notifiche non arrivano da nessuna parte (Fase 4)."""
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "notificationclick" in response.text
    assert 'id="enable-push"' in client.get("/").text


def test_il_manifest_e_l_icona_sono_serviti(client: TestClient):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert json.loads(manifest.text)["display"] == "standalone"
    assert client.get("/icon.svg").status_code == 200


def test_la_sezione_case_e_nel_documento(client: TestClient):
    """Tab di primo livello "Case": prenotazioni (due viste) e cambusa (Fase 7)."""
    page = client.get("/").text
    assert 'id="tab-houses"' in page
    assert 'id="houses-section"' in page
    assert 'id="house-select"' in page
    assert 'id="subtab-bookings"' in page and 'id="subtab-pantry"' in page
    assert 'id="view-calendar"' in page and 'id="view-list"' in page
    assert 'id="month-grid"' in page
    assert 'id="booking-form"' in page
    assert 'id="booking-priority"' in page
    assert 'id="product-form"' in page


def test_scelte_multiple_e_compiti_ricorrenti_nel_documento(client: TestClient):
    """Piu' persone e piu' giorni in un tocco; il compito che si ripete ogni settimana."""
    page = client.get("/").text
    assert 'id="entry-people"' in page
    assert 'id="slot-people"' in page and 'id="slot-weekdays"' in page
    assert 'id="task-recurring"' in page and 'id="task-weekdays"' in page
    assert 'id="recurring-tasks"' in page
