"""Invio delle notifiche Web Push e generazione delle chiavi VAPID.

Due cose sole: tradurre una sottoscrizione + un payload in una chiamata a
`pywebpush`, e stampare una coppia di chiavi nuove da incollare nel `.env`.
La logica di *quando* mandare una notifica sta in app/reminders.py, il
*quando* vero e proprio in app/scheduler.py. Vedi docs/notifiche.md.

Uso (da backend/, una volta sola per installazione):
    python -m app.push keys
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable

from typing import Annotated

from cryptography.hazmat.primitives import serialization
from fastapi import Depends
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode, num_to_bytes
from pywebpush import WebPushException, webpush

from app.config import Settings, get_settings
from app.models import PushSubscription

log = logging.getLogger(__name__)

# Quanto il push service tiene la notifica in coda se il telefono e' spento o
# senza rete. Un'ora: un promemoria piu' vecchio di cosi' non serve piu' a
# nessuno, tanto vale che scada da solo invece di arrivare a notte fonda.
PUSH_TTL = 3600  # secondi

# Firma un invio: riceve la sottoscrizione e il payload gia' pronto.
Sender = Callable[[PushSubscription, dict], None]


class PushError(Exception):
    """Invio non riuscito."""


class PushGone(PushError):
    """Il push service non conosce piu' questa sottoscrizione (404/410).

    Il browser l'ha buttata: la riga va cancellata, non ritentata.
    """


class PushFailed(PushError):
    """Qualunque altro errore: la sottoscrizione resta, l'invio si perde."""


def subscription_info(subscription: PushSubscription) -> dict:
    """La forma che pywebpush si aspetta, identica a subscription.toJSON() del browser."""
    return {
        "endpoint": subscription.endpoint,
        "keys": {
            "p256dh": subscription.p256dh_key,
            "auth": subscription.auth_key,
        },
    }


def make_sender(settings: Settings) -> Sender:
    """Costruisce la funzione di invio legata a queste chiavi VAPID.

    Ritornare una funzione invece di leggere le impostazioni da dentro serve
    ai test: `run_due_reminders` riceve un `Sender` finto e non sa nemmeno che
    esiste la rete.
    """

    def send(subscription: PushSubscription, payload: dict) -> None:
        try:
            webpush(
                subscription_info=subscription_info(subscription),
                data=json.dumps(payload),
                vapid_private_key=settings.vapid_private_key,
                # Dizionario nuovo a ogni invio: pywebpush ci scrive dentro
                # `aud` (l'origine del push service) e non lo ripulisce, quindi
                # riusarlo firmerebbe la seconda notifica per il destinatario
                # della prima.
                vapid_claims={"sub": settings.vapid_subject},
                ttl=PUSH_TTL,
            )
        except WebPushException as err:
            # `status_code` e' None se non siamo nemmeno arrivati a una
            # risposta (DNS, rete): quello e' un errore temporaneo.
            status = err.status_code
            if status in (404, 410):
                raise PushGone(f"sottoscrizione non piu' valida ({status})") from err
            raise PushFailed(f"invio fallito ({status or err})") from err

    return send


def get_sender(settings: Annotated[Settings, Depends(get_settings)]) -> Sender:
    """Dependency FastAPI: nei test si sostituisce con un invio finto."""
    return make_sender(settings)


# --- Chiavi VAPID ----------------------------------------------------------


def generate_keys() -> tuple[str, str]:
    """Nuova coppia VAPID come (pubblica, privata), entrambe base64url.

    La pubblica e' il punto non compresso (87 caratteri): e' quella che il
    browser vuole come `applicationServerKey`. La privata e' il valore grezzo
    a 32 byte (43 caratteri), la forma che `pywebpush` accetta come stringa,
    cosi' non servono file .pem da custodire sul VPS.
    """
    vapid = Vapid02()
    vapid.generate_keys()
    public = b64urlencode(
        vapid.public_key.public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
    )
    private = b64urlencode(
        num_to_bytes(vapid.private_key.private_numbers().private_value, 32)
    )
    return public, private


def format_keys(public: str, private: str, subject: str) -> str:
    return (
        "Chiavi VAPID nuove. Incolla queste tre righe nel .env (non nel repository):\n"
        "\n"
        f"VAPID_PUBLIC_KEY={public}\n"
        f"VAPID_PRIVATE_KEY={private}\n"
        f"VAPID_SUBJECT={subject}\n"
        "\n"
        "Cambiarle piu' avanti invalida tutte le sottoscrizioni esistenti:\n"
        "ogni telefono dovrebbe riattivare le notifiche dall'app."
    )


def run(argv: list[str]) -> str:
    parser = argparse.ArgumentParser(
        prog="python -m app.push", description="Chiavi per le notifiche Web Push."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    keys = sub.add_parser("keys", help="genera una coppia di chiavi VAPID")
    keys.add_argument(
        "--subject",
        default="mailto:cambia@example.com",
        help="contatto per il push service, es. mailto:tu@example.com",
    )
    args = parser.parse_args(argv)
    if args.command == "keys":
        public, private = generate_keys()
        return format_keys(public, private, args.subject)
    raise AssertionError(args.command)


def main(argv: list[str] | None = None) -> int:
    print(run(sys.argv[1:] if argv is None else argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
