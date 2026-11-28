"""Endpoint delle notifiche: chiave pubblica, sottoscrizione, prova.

Niente esce in rete: l'invio e' il FakeSender di conftest.py. Qui si verifica
che la sottoscrizione sia del *dispositivo* e che resti una riga sola per
telefono, qualunque cosa faccia chi la registra. Disegno in docs/notifiche.md.
"""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings, get_settings
from app.devices import revoke_device
from app.main import app
from app.models import PushSubscription
from app.push import PushFailed, PushGone
from tests.conftest import NOW, VAPID_PUBLIC, as_device, subscription_body


def righe(db) -> list[PushSubscription]:
    db.expire_all()
    return list(db.scalars(select(PushSubscription).order_by(PushSubscription.id)))


def senza_chiavi() -> None:
    """Toglie le chiavi VAPID all'applicazione, come su un server appena installato."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, app_env="test", database_url="sqlite://"
    )


# --- Chiave pubblica -------------------------------------------------------


def test_la_chiave_pubblica_e_quella_configurata(client: TestClient, device_token):
    response = client.get("/api/push/key", headers=as_device(device_token()))
    assert response.status_code == 200
    assert response.json() == {"public_key": VAPID_PUBLIC}


def test_la_chiave_pubblica_richiede_un_chiamante(client: TestClient):
    """Sotto /api l'unico endpoint senza identita' resta il riscatto della chiave."""
    # Il client di conftest manda sempre X-Person-Id: qui ne serve uno nudo.
    anonimo = TestClient(app)
    assert anonimo.get("/api/push/key").status_code == 401


def test_senza_chiavi_vapid_le_notifiche_sono_503(client: TestClient, device_token):
    token = device_token()
    senza_chiavi()

    assert client.get("/api/push/key", headers=as_device(token)).status_code == 503
    iscrizione = client.post(
        "/api/push/subscribe",
        json=subscription_body("https://push.example.com/a"),
        headers=as_device(token),
    )
    assert iscrizione.status_code == 503
    assert "non configurate" in iscrizione.json()["detail"]


# --- Sottoscrizione --------------------------------------------------------


def test_serve_il_token_del_dispositivo(client: TestClient, db):
    """Con X-Person-Id non c'e' nessun telefono a cui legare la sottoscrizione."""
    response = client.post(
        "/api/push/subscribe", json=subscription_body("https://push.example.com/a")
    )
    assert response.status_code == 401
    assert "dispositivo" in response.json()["detail"]
    assert righe(db) == []


def test_sottoscrizione_riuscita(client: TestClient, db, people, device_token):
    token = device_token("Nonna")
    response = client.post(
        "/api/push/subscribe",
        json=subscription_body("https://push.example.com/nonna"),
        headers=as_device(token),
    )
    assert response.status_code == 201

    (riga,) = righe(db)
    assert riga.endpoint == "https://push.example.com/nonna"
    assert riga.device.person.name == "Nonna"
    assert riga.last_sent_at is None


def test_risottoscriversi_non_lascia_doppioni(client: TestClient, db, device_token):
    token = device_token("Nonna")
    for endpoint in ("https://push.example.com/vecchio", "https://push.example.com/nuovo"):
        assert (
            client.post(
                "/api/push/subscribe",
                json=subscription_body(endpoint),
                headers=as_device(token),
            ).status_code
            == 201
        )

    (riga,) = righe(db)
    assert riga.endpoint == "https://push.example.com/nuovo"


def test_lo_stesso_endpoint_passa_al_dispositivo_nuovo(client: TestClient, db, device_token):
    """Stesso telefono, chiave nuova: l'endpoint non deve restare al device vecchio."""
    endpoint = "https://push.example.com/stesso-telefono"
    vecchio = device_token("Nonna", "prima installazione")
    client.post(
        "/api/push/subscribe", json=subscription_body(endpoint), headers=as_device(vecchio)
    )

    nuovo = device_token("Nonna", "dopo la chiave nuova")
    client.post(
        "/api/push/subscribe", json=subscription_body(endpoint), headers=as_device(nuovo)
    )

    (riga,) = righe(db)
    assert riga.endpoint == endpoint
    assert riga.device.label == "dopo la chiave nuova"


def test_dispositivo_revocato_non_si_sottoscrive(client: TestClient, db, new_key):
    device, key = new_key("Nonna")
    token = client.post("/api/auth/redeem", json={"key": key}).json()["token"]
    revoke_device(db, device.id, NOW)

    response = client.post(
        "/api/push/subscribe",
        json=subscription_body("https://push.example.com/nonna"),
        headers=as_device(token),
    )
    assert response.status_code == 401
    assert righe(db) == []


# --- Notifica di prova -----------------------------------------------------


def test_la_prova_arriva_solo_a_chi_la_chiede(client: TestClient, sender, subscribe):
    token, endpoint = subscribe("Nonna", "https://push.example.com/nonna")
    subscribe("Mamma", "https://push.example.com/mamma")

    response = client.post("/api/push/test", headers=as_device(token))
    assert response.status_code == 202
    assert sender.endpoints == [endpoint]
    assert sender.inviati[0][1]["title"] == "Dashboard Famiglia"


def test_la_prova_aggiorna_l_ultimo_invio(client: TestClient, db, sender, subscribe):
    token, _ = subscribe("Nonna")
    client.post("/api/push/test", headers=as_device(token))

    (riga,) = righe(db)
    assert riga.last_sent_at == NOW


def test_la_prova_senza_sottoscrizione_e_404(client: TestClient, device_token):
    response = client.post("/api/push/test", headers=as_device(device_token()))
    assert response.status_code == 404
    assert "non ha ancora attivato" in response.json()["detail"]


def test_la_prova_riporta_l_errore_del_push_service(client: TestClient, sender, subscribe):
    """Il motivo vero deve tornare al telefono: in Fase 5 si legge li', non nei log."""
    token, _ = subscribe("Nonna")
    sender.fallisci_con = PushFailed("invio fallito (500)")

    response = client.post("/api/push/test", headers=as_device(token))
    assert response.status_code == 502
    assert "500" in response.json()["detail"]


def test_la_prova_su_sottoscrizione_morta_la_cancella(client: TestClient, db, sender, subscribe):
    token, _ = subscribe("Nonna")
    sender.fallisci_con = PushGone("sottoscrizione non piu' valida (410)")

    response = client.post("/api/push/test", headers=as_device(token))
    assert response.status_code == 404
    assert "riattiva" in response.json()["detail"]
    assert righe(db) == []
