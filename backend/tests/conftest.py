"""Fixture condivise: DB SQLite in memoria, orologio finto, client autenticato.

Ogni test parte da un database vuoto con tre persone (Luca, Mamma, Nonna,
che e' proprietaria delle case) e le tre case del seed. L'istante corrente e' fissato a NOW e si sposta con `clock.advance(...)`, cosi'
i test sulla board sono deterministici.

Le notifiche (Fase 4) non escono mai in rete: le impostazioni di test portano
chiavi VAPID finte e l'invio si sostituisce con `FakeSender`.
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.clock import get_now
from app.config import Settings, get_settings
from app.db import Base, get_db
from app.devices import create_device
from app.main import app
from app.models import Device, House, Person, PushSubscription
from app.push import PushError, get_sender
from app.seed import seed_houses

NOW = datetime(2026, 9, 10, 10, 0, tzinfo=UTC)

# Chiavi finte ma della forma giusta: servono solo a far dire "si'" a
# `push_enabled`, perche' l'invio vero e' sempre sostituito da FakeSender.
VAPID_PUBLIC = "B" + "a" * 86
VAPID_PRIVATE = "b" * 43
VAPID_SUBJECT = "mailto:prove@example.com"


@pytest.fixture(scope="session", autouse=True)
def ambiente_di_test() -> Iterator[None]:
    """Dice all'applicazione che questa e' la suite di test, prima di ogni test.

    Serve al lifespan di `app.main`, che gira anche sotto TestClient e che le
    `dependency_overrides` non raggiungono: senza questa riga lo scheduler dei
    promemoria partirebbe davvero e scriverebbe sul database di sviluppo
    mentre i test girano.
    """
    precedente = os.environ.get("APP_ENV")
    os.environ["APP_ENV"] = "test"
    get_settings.cache_clear()
    yield
    if precedente is None:
        os.environ.pop("APP_ENV", None)
    else:
        os.environ["APP_ENV"] = precedente
    get_settings.cache_clear()


def at(**delta: float) -> datetime:
    """NOW spostato di un timedelta, es. at(hours=2), at(days=-1)."""
    return NOW + timedelta(**delta)


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def db(session_factory) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def people(db: Session) -> dict[str, Person]:
    members = [
        Person(name="Luca", color="#2563EB"),
        Person(name="Mamma", color="#DB2777"),
        Person(name="Nonna", color="#7C3AED", is_house_owner=True),
    ]
    db.add_all(members)
    db.commit()
    return {p.name: p for p in members}


@pytest.fixture
def houses(db: Session) -> dict[str, House]:
    """Le tre case del seed, per nome: houses["Casa al mare"]."""
    seed_houses(db)
    return {h.name: h for h in db.scalars(select(House))}


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url="sqlite://",
        vapid_public_key=VAPID_PUBLIC,
        vapid_private_key=VAPID_PRIVATE,
        vapid_subject=VAPID_SUBJECT,
    )


@pytest.fixture
def client(session_factory, clock, people, houses, settings, sender) -> Iterator[TestClient]:
    def override_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_now] = lambda: clock.now
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_sender] = lambda: sender
    with TestClient(app, headers={"X-Person-Id": str(people["Luca"].id)}) as c:
        yield c
    app.dependency_overrides.clear()


def as_person(person: Person) -> dict[str, str]:
    """Header per chiamare come un'altra persona: client.get(..., headers=as_person(mamma))."""
    return {"X-Person-Id": str(person.id)}


def as_device(token: str) -> dict[str, str]:
    """Header di un telefono gia' attivato: client.get(..., headers=as_device(token))."""
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def new_key(db: Session, people: dict[str, Person]):
    """Crea un dispositivo con chiave monouso: `device, key = new_key("Nonna")`."""

    def make(person_name: str = "Nonna", label: str | None = "iPhone di prova") -> tuple[Device, str]:
        return create_device(db, person_name, label)

    return make


# --- Notifiche push (Fase 4) -----------------------------------------------


class FakeSender:
    """Invio finto: registra (sottoscrizione, payload) invece di uscire in rete.

    `fallisci_con` fa sollevare un errore al posto dell'invio, per provare i
    due casi che contano: PushGone (la riga va cancellata) e PushFailed (la
    riga resta).
    """

    def __init__(self) -> None:
        self.inviati: list[tuple[PushSubscription, dict]] = []
        self.fallisci_con: PushError | None = None

    def __call__(self, subscription: PushSubscription, payload: dict) -> None:
        if self.fallisci_con is not None:
            raise self.fallisci_con
        self.inviati.append((subscription, payload))

    @property
    def endpoints(self) -> list[str]:
        return [s.endpoint for s, _ in self.inviati]


@pytest.fixture
def sender() -> FakeSender:
    return FakeSender()


@pytest.fixture
def device_token(client: TestClient, new_key):
    """Telefono gia' attivato: `token = device_token("Nonna")`."""

    def make(person_name: str = "Nonna", label: str | None = "iPhone di prova") -> str:
        _, key = new_key(person_name, label)
        response = client.post("/api/auth/redeem", json={"key": key})
        assert response.status_code == 200, response.text
        return response.json()["token"]

    return make


def subscription_body(endpoint: str) -> dict:
    """Corpo di POST /api/push/subscribe, nella forma che manda il browser."""
    return {
        "endpoint": endpoint,
        "keys": {"p256dh": "p256dh-" + endpoint[-6:], "auth": "auth-" + endpoint[-6:]},
    }


@pytest.fixture
def subscribe(client: TestClient, device_token):
    """Telefono attivato e iscritto alle notifiche: ritorna (token, endpoint)."""

    def make(person_name: str = "Nonna", endpoint: str | None = None) -> tuple[str, str]:
        token = device_token(person_name)
        endpoint = endpoint or f"https://push.example.com/{person_name.lower()}"
        response = client.post(
            "/api/push/subscribe",
            json=subscription_body(endpoint),
            headers=as_device(token),
        )
        assert response.status_code == 201, response.text
        return token, endpoint

    return make
