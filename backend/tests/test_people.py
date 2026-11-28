from app.config import Settings, get_settings
from app.main import app


def test_lista_persone_attive_in_ordine(client, people):
    response = client.get("/api/people")
    assert response.status_code == 200
    names = [p["name"] for p in response.json()]
    assert names == ["Luca", "Mamma", "Nonna"]
    assert response.json()[0]["color"] == "#2563EB"


def test_senza_header_e_401(client):
    response = client.get("/api/people", headers={"X-Person-Id": ""})
    assert response.status_code in (401, 422)
    response = client.get("/api/board", headers={"X-Person-Id": "999"})
    assert response.status_code == 401


def test_header_di_sviluppo_ignorato_in_produzione(client):
    # Dalla Fase 3 in produzione vale solo il token del dispositivo: 401, non 503.
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_env="production")
    response = client.get("/api/people")
    assert response.status_code == 401
    assert response.json()["detail"] == "Dispositivo non autorizzato."
