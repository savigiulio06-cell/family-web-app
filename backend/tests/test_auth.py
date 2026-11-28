"""Accesso della Fase 3: chiave monouso, token dispositivo, revoca.

I test della Fase 1 continuano a usare X-Person-Id (vedi conftest.py): qui si
verifica che il token abbia la precedenza e che in produzione resti l'unica
strada. Dettagli del disegno in docs/accesso.md.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.auth import LAST_SEEN_INTERVAL
from app.clock import get_now
from app.config import Settings, get_settings
from app.db import SQLITE_BUSY_TIMEOUT, Base, get_db, make_engine
from app.devices import create_device, revoke_device
from app.main import app
from app.models import Device, Person
from app.security import format_key
from tests.conftest import NOW, as_device, as_person


def redeem(client, key):
    return client.post("/api/auth/redeem", json={"key": key})


# --- Riscatto della chiave -------------------------------------------------


def test_riscatto_riuscito_da_un_token_che_funziona(client, people, new_key):
    device, key = new_key("Nonna", "iPhone di Nonna")

    # La chiave si puo' digitare com'e' stampata: trattini e minuscole passano.
    response = redeem(client, format_key(key).lower())
    assert response.status_code == 200
    body = response.json()
    assert body["person"]["name"] == "Nonna"
    assert body["device"] == {"id": device.id, "label": "iPhone di Nonna"}
    assert len(body["token"]) > 20

    me = client.get("/api/auth/me", headers=as_device(body["token"]))
    assert me.status_code == 200
    assert me.json()["id"] == people["Nonna"].id
    assert client.get("/api/board", headers=as_device(body["token"])).status_code == 200


def test_chiave_sconosciuta_e_401(client, new_key):
    new_key("Nonna")
    assert redeem(client, "ABCD-EFGH-JKMN-PQRS").status_code == 401


def test_chiave_gia_usata_e_409(client, new_key):
    _, key = new_key("Nonna")
    assert redeem(client, key).status_code == 200

    response = redeem(client, key)
    assert response.status_code == 409
    assert "gia' usata" in response.json()["detail"]


def test_chiave_di_dispositivo_revocato_e_401(client, db, new_key):
    device, key = new_key("Nonna")
    revoke_device(db, device.id, NOW)
    assert redeem(client, key).status_code == 401


def test_chiave_di_persona_disattivata_e_401(client, db, people, new_key):
    _, key = new_key("Nonna")
    people["Nonna"].is_active = False
    db.commit()
    assert redeem(client, key).status_code == 401


def test_formato_sbagliato_e_422(client, new_key):
    _, key = new_key("Nonna")
    assert redeem(client, key[:-1]).status_code == 422  # troppo corta
    assert redeem(client, key[:-1] + "0").status_code == 422  # simbolo ambiguo escluso
    assert redeem(client, "").status_code == 422


def test_riscatti_paralleli_lasciano_un_solo_token(tmp_path, clock):
    """Due POST simultanei con la stessa chiave: uno passa, l'altro riceve 409.

    Serve un database su file e due thread veri: con lo SQLite in memoria dei
    test la connessione e' una sola e non ci sarebbe nessuna corsa da vincere.
    """
    engine = make_engine(f"sqlite:///{(tmp_path / 'parallelo.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with factory() as setup:
        setup.add(Person(name="Nonna", color="#7C3AED"))
        setup.commit()
        device, key = create_device(setup, "Nonna", "iPhone di Nonna")
        device_id = device.id

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_now] = lambda: clock.now
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, app_env="test", database_url="sqlite://"
    )
    try:
        client = TestClient(app)
        start = Barrier(2)

        def attempt():
            start.wait(timeout=5)
            return client.post("/api/auth/redeem", json={"key": key})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [f.result() for f in [pool.submit(attempt), pool.submit(attempt)]]

        assert sorted(r.status_code for r in responses) == [200, 409]

        vincente = next(r for r in responses if r.status_code == 200)
        token = vincente.json()["token"]
        assert client.get("/api/auth/me", headers=as_device(token)).status_code == 200
    finally:
        app.dependency_overrides.clear()

    with factory() as check:
        stored = check.get(Device, device_id)
        assert stored.consumed_at is not None
        assert stored.token_hash is not None
    engine.dispose()


def test_il_busy_timeout_e_esplicito(tmp_path):
    """Il 409 del test qui sopra dipende da questo valore.

    A 0 (il default del motore SQLite) il perdente della corsa non aspetterebbe
    il lock: riceverebbe "database is locked", cioe' un 500.
    """
    engine = make_engine(f"sqlite:///{(tmp_path / 'timeout.db').as_posix()}")
    with engine.connect() as conn:
        atteso = int(SQLITE_BUSY_TIMEOUT * 1000)
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == atteso
    engine.dispose()


# --- Identita' via token ---------------------------------------------------


def test_token_inventato_e_401(client, new_key):
    new_key("Nonna")
    assert client.get("/api/board", headers=as_device("non-esiste")).status_code == 401


def test_token_di_dispositivo_revocato_e_401(client, db, new_key):
    device, key = new_key("Nonna")
    token = redeem(client, key).json()["token"]
    assert client.get("/api/auth/me", headers=as_device(token)).status_code == 200

    revoke_device(db, device.id, NOW)

    response = client.get("/api/auth/me", headers=as_device(token))
    assert response.status_code == 401
    assert response.json()["detail"] == "Dispositivo non autorizzato."


def test_token_di_persona_disattivata_e_401(client, db, people, new_key):
    _, key = new_key("Nonna")
    token = redeem(client, key).json()["token"]
    people["Nonna"].is_active = False
    db.commit()
    assert client.get("/api/auth/me", headers=as_device(token)).status_code == 401


def test_il_token_vince_sull_header_di_sviluppo(client, people, new_key):
    _, key = new_key("Nonna")
    token = redeem(client, key).json()["token"]

    # Il client di test manda gia' X-Person-Id: Luca. Il Bearer ha la precedenza.
    headers = {**as_person(people["Luca"]), **as_device(token)}
    assert client.get("/api/auth/me", headers=headers).json()["name"] == "Nonna"


def test_in_produzione_passa_solo_il_token(client, new_key):
    _, key = new_key("Nonna")
    token = redeem(client, key).json()["token"]

    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_env="production")

    # L'header di sviluppo non e' piu' una strada: 401, non piu' il 503 della Fase 1.
    response = client.get("/api/people")
    assert response.status_code == 401
    assert client.get("/api/people", headers=as_device(token)).status_code == 200


# --- last_seen_at ----------------------------------------------------------


def test_ultimo_accesso_scritto_al_riscatto_e_aggiornato_di_rado(
    client, db, clock, new_key
):
    device, key = new_key("Nonna")
    token = redeem(client, key).json()["token"]

    def last_seen():
        db.expire_all()
        return db.get(Device, device.id).last_seen_at

    assert last_seen() == NOW

    # Un poll poco dopo non riscrive: sarebbero cinque scritture ogni 30 secondi.
    clock.advance(minutes=5)
    client.get("/api/board", headers=as_device(token))
    assert last_seen() == NOW

    clock.advance(seconds=LAST_SEEN_INTERVAL.total_seconds())
    client.get("/api/board", headers=as_device(token))
    assert last_seen() == clock.now
