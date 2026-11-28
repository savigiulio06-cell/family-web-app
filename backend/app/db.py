"""Accesso al database: engine SQLAlchemy, sessioni e tipi condivisi."""

from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.config import get_settings


# Quanto una scrittura aspetta il lock di un'altra prima di arrendersi.
# E' lo stesso valore che il driver userebbe di suo, scritto qui perche' da
# questo dipende il 409 sui riscatti simultanei della stessa chiave (vedi
# docs/accesso.md): a 0, il default del motore SQLite, il perdente della corsa
# riceverebbe "database is locked", cioe' un 500 invece di una risposta sensata.
SQLITE_BUSY_TIMEOUT = 5.0  # secondi


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator[datetime]):
    """Datetime salvato in UTC e restituito sempre come datetime *aware*.

    SQLite non conserva il fuso orario: senza questo tipo un datetime aware
    verrebbe scritto e riletto come naive, e i confronti con `utcnow()`
    esploderebbero. In scrittura rifiuta i naive (bug del chiamante), in
    lettura riattacca UTC.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("i datetime devono essere timezone-aware (UTC)")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


def make_engine(database_url: str) -> Engine:
    connect_args = {}
    if database_url.startswith("sqlite"):
        # Le sessioni possono essere usate da thread diversi (threadpool di FastAPI).
        connect_args["check_same_thread"] = False
        connect_args["timeout"] = SQLITE_BUSY_TIMEOUT
    engine = create_engine(database_url, connect_args=connect_args)
    if database_url.startswith("sqlite"):
        # SQLite ignora le foreign key finche' non lo si chiede esplicitamente.
        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Dependency FastAPI: una sessione per richiesta, chiusa a fine richiesta."""
    with SessionLocal() as session:
        yield session
