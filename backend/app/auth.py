"""Identita' del chiamante.

Fase 3: la persona corrente arriva dal token del dispositivo, nell'header
`Authorization: Bearer <token>` (tabella `devices`, vedi docs/accesso.md).
L'header `X-Person-Id` resta solo per sviluppo e test; in produzione e'
ignorato. Se arrivano entrambi vince il Bearer.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import get_now
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Device, Person
from app.security import hash_secret

# `last_seen_at` si aggiorna al piu' ogni tanto: una scrittura a ogni poll
# della board (30 s per telefono) sarebbe inutile.
LAST_SEEN_INTERVAL = timedelta(minutes=10)

def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Dispositivo non autorizzato."
    )


def _bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _device_from_token(db: Session, token: str, now: datetime) -> Device:
    device = db.scalar(select(Device).where(Device.token_hash == hash_secret(token)))
    if (
        device is None
        or device.consumed_at is None
        or device.revoked_at is not None
        or not device.person.is_active
    ):
        raise _unauthorized()
    if device.last_seen_at is None or now - device.last_seen_at >= LAST_SEEN_INTERVAL:
        device.last_seen_at = now
        db.commit()
    return device


def _person_from_token(db: Session, token: str, now: datetime) -> Person:
    return _device_from_token(db, token, now).person


def _person_from_dev_header(db: Session, x_person_id: int | None) -> Person:
    if x_person_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Manca il token del dispositivo (o X-Person-Id, solo in sviluppo).",
        )
    person = db.get(Person, x_person_id)
    if person is None or not person.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Persona sconosciuta.")
    return person


def get_current_person(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
    authorization: Annotated[str | None, Header()] = None,
    x_person_id: Annotated[int | None, Header()] = None,
) -> Person:
    token = _bearer_token(authorization)
    if token is not None:
        return _person_from_token(db, token, now)
    if settings.app_env == "production":
        raise _unauthorized()
    return _person_from_dev_header(db, x_person_id)


CurrentPerson = Annotated[Person, Depends(get_current_person)]


def get_current_device(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    authorization: Annotated[str | None, Header()] = None,
) -> Device:
    """Il telefono che sta chiamando, non solo la persona.

    Serve alle notifiche (Fase 4): una sottoscrizione push e' di un
    dispositivo. Qui il Bearer e' l'unica strada anche fuori produzione,
    perche' dietro `X-Person-Id` non c'e' nessun telefono a cui legarla.
    """
    token = _bearer_token(authorization)
    if token is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Serve il token del dispositivo: qui X-Person-Id non basta.",
        )
    return _device_from_token(db, token, now)


CurrentDevice = Annotated[Device, Depends(get_current_device)]
