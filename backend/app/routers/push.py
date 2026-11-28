"""Notifiche push: chiave pubblica, sottoscrizione di un telefono, prova.

La sottoscrizione appartiene al *dispositivo*, non alla persona: questi
endpoint chiedono `CurrentDevice`, cioe' il token della Fase 3, e con
`X-Person-Id` rispondono 401. Vedi docs/notifiche.md.
"""

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.auth import CurrentDevice, CurrentPerson
from app.clock import get_now
from app.config import Settings, get_settings
from app.db import get_db
from app.models import PushSubscription
from app.push import PushFailed, PushGone, Sender, get_sender
from app.schemas import PushKeyOut, PushSubscriptionIn

router = APIRouter(prefix="/api/push", tags=["push"])

log = logging.getLogger(__name__)

NON_CONFIGURATE = "Notifiche non configurate su questo server."
NON_ISCRITTO = "Questo telefono non ha ancora attivato le notifiche."


def configured_settings(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Settings:
    """Senza chiavi VAPID le notifiche non esistono: meglio dirlo chiaro che fingere."""
    if not settings.push_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NON_CONFIGURATE)
    return settings


ConfiguredSettings = Annotated[Settings, Depends(configured_settings)]


@router.get("/key", response_model=PushKeyOut)
def public_key(_: CurrentPerson, settings: ConfiguredSettings) -> PushKeyOut:
    """La chiave pubblica VAPID, che il browser usa come applicationServerKey.

    Non e' un segreto (finisce in ogni browser), ma resta dietro l'identita'
    come tutto il resto di /api: l'unica eccezione e' il riscatto della chiave.
    """
    return PushKeyOut(public_key=settings.vapid_public_key)


@router.post("/subscribe", status_code=status.HTTP_201_CREATED)
def subscribe(
    payload: PushSubscriptionIn,
    device: CurrentDevice,
    db: Annotated[Session, Depends(get_db)],
    _: ConfiguredSettings,
) -> Response:
    """Registra dove mandare le notifiche a questo telefono.

    Idempotente: una riga per dispositivo. Prima cancella quelle dello stesso
    telefono o dello stesso endpoint (un telefono che rifa' la procedura, o
    una chiave nuova sullo stesso apparecchio), poi inserisce. Cosi'
    risottoscriversi dieci volte non lascia doppioni ne' viola l'unicita'
    dell'endpoint.
    """
    db.execute(
        delete(PushSubscription).where(
            or_(
                PushSubscription.device_id == device.id,
                PushSubscription.endpoint == payload.endpoint,
            )
        )
    )
    db.add(
        PushSubscription(
            device_id=device.id,
            endpoint=payload.endpoint,
            p256dh_key=payload.keys.p256dh,
            auth_key=payload.keys.auth,
        )
    )
    db.commit()
    log.info("notifiche attivate per il dispositivo %s", device.id)
    return Response(status_code=status.HTTP_201_CREATED)


@router.post("/test", status_code=status.HTTP_202_ACCEPTED)
def send_test(
    device: CurrentDevice,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    _: ConfiguredSettings,
) -> Response:
    """Manda una notifica di prova al solo telefono che chiama.

    Serve in Fase 5, sul VPS: e' la differenza fra provare le notifiche in tre
    secondi e creare un compito con il promemoria fra un minuto. Se il push
    service rifiuta, il motivo torna nella risposta invece di finire solo nei
    log del server.
    """
    subscription = db.scalar(
        select(PushSubscription).where(PushSubscription.device_id == device.id)
    )
    if subscription is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NON_ISCRITTO)

    payload = {
        "title": "Dashboard Famiglia",
        "body": "Notifiche attive: e' arrivata, funziona.",
        "url": "/",
        "tag": "prova",
    }
    try:
        send(subscription, payload)
    except PushGone as err:
        db.delete(subscription)
        db.commit()
        log.info("prova fallita, sottoscrizione %s rimossa: %s", subscription.id, err)
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "La sottoscrizione non e' piu' valida: riattiva le notifiche.",
        ) from err
    except PushFailed as err:
        log.warning("prova fallita per il dispositivo %s: %s", device.id, err)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Il servizio di notifiche ha rifiutato l'invio: {err}",
        ) from err

    subscription.last_sent_at = now
    db.commit()
    return Response(status_code=status.HTTP_202_ACCEPTED)
