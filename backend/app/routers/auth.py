"""Accesso: riscatto della chiave monouso e identita' corrente.

`POST /api/auth/redeem` e' l'unico endpoint sotto /api che non richiede
identita': e' il modo in cui un telefono la ottiene. Vedi docs/accesso.md.
"""

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import CurrentPerson
from app.clock import get_now
from app.db import get_db
from app.models import Device, Person
from app.schemas import PersonOut, RedeemIn, RedeemOut
from app.security import generate_token, hash_secret

router = APIRouter(prefix="/api/auth", tags=["auth"])

log = logging.getLogger(__name__)

GIA_USATA = "Chiave gia' usata. Chiedi a Luca una chiave nuova."


@router.post("/redeem", response_model=RedeemOut)
def redeem_key(
    payload: RedeemIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> RedeemOut:
    """Consuma una chiave monouso e restituisce il token persistente del dispositivo."""
    client = request.client.host if request.client else "?"
    device = db.scalar(select(Device).where(Device.key_hash == hash_secret(payload.key)))

    if device is None or device.revoked_at is not None or not device.person.is_active:
        log.warning("redeem rifiutato da %s: chiave non riconosciuta", client)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Chiave non riconosciuta.")
    if device.consumed_at is not None:
        log.warning("redeem rifiutato da %s: chiave gia' usata (device %s)", client, device.id)
        raise HTTPException(status.HTTP_409_CONFLICT, GIA_USATA)

    device_id = device.id
    # Chiude la sessione prima di scrivere: con pysqlite e' un no-op, perche'
    # una SELECT non apre nessuna transazione, ma tiene l'UPDATE in una
    # transazione tutta sua a prescindere da cosa e' stato letto prima.
    db.commit()

    # `consumed_at IS NULL` ripetuto nella WHERE decide chi vince tra due
    # riscatti simultanei: SQLite serializza le scritture, quindi il secondo
    # aggiorna zero righe e riceve 409. Il controllo in lettura qui sopra non
    # basterebbe, perche' entrambi possono superarlo prima che uno scriva.
    # Che il perdente *aspetti* il lock invece di fallire con "database is
    # locked" dipende dal busy timeout della connessione (SQLITE_BUSY_TIMEOUT
    # in app/db.py).
    token = generate_token()
    result = db.execute(
        update(Device)
        .where(Device.id == device_id, Device.consumed_at.is_(None))
        .values(token_hash=hash_secret(token), consumed_at=now, last_seen_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        log.warning("redeem rifiutato da %s: chiave consumata in parallelo", client)
        raise HTTPException(status.HTTP_409_CONFLICT, GIA_USATA)
    db.commit()

    device = db.get(Device, device_id)
    log.info("device %s attivato per %s da %s", device.id, device.person.name, client)
    return RedeemOut(
        token=token,
        person=PersonOut.model_validate(device.person),
        device=device,
    )


@router.get("/me", response_model=PersonOut)
def me(person: CurrentPerson) -> Person:
    """Chi sono. Serve al frontend all'avvio e conferma che il token e' ancora valido."""
    return person
