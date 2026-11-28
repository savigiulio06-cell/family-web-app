"""Gestione dei dispositivi: chiavi monouso, elenco, revoca.

Non e' un endpoint: si lancia a mano (da backend/, sul VPS via SSH), come
`app.seed`. La chiave viene stampata una volta sola e non e' recuperabile.

Uso:
    python -m app.devices new --person Nonna --label "iPhone di Nonna"
    python -m app.devices list
    python -m app.devices revoke 3
"""

import argparse
import sys
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.db import SessionLocal
from app.models import Device, Person
from app.security import format_key, generate_key, hash_secret


class DeviceError(Exception):
    """Errore d'uso dello script (persona inesistente, id sbagliato...)."""


def create_device(db: Session, person_name: str, label: str | None) -> tuple[Device, str]:
    """Nuovo dispositivo con chiave monouso. Ritorna (device, chiave in chiaro)."""
    person = db.scalar(select(Person).where(Person.name == person_name))
    if person is None or not person.is_active:
        raise DeviceError(f"Nessuna persona attiva chiamata '{person_name}'.")
    key = generate_key()
    device = Device(person_id=person.id, label=label, key_hash=hash_secret(key))
    db.add(device)
    db.commit()
    db.refresh(device)
    return device, key


def list_devices(db: Session) -> list[Device]:
    return list(db.scalars(select(Device).order_by(Device.id)))


def revoke_device(db: Session, device_id: int, now: datetime) -> Device:
    """Spegne un dispositivo: dalla richiesta successiva il suo token riceve 401.

    Vale anche per una chiave generata e mai usata. Idempotente: revocare due
    volte non cambia la data della prima revoca.
    """
    device = db.get(Device, device_id)
    if device is None:
        raise DeviceError(f"Nessun dispositivo con id {device_id}.")
    if device.revoked_at is None:
        device.revoked_at = now
        db.commit()
        db.refresh(device)
    return device


# --- Presentazione ---------------------------------------------------------


def _local(dt: datetime | None) -> str:
    """Data in ora locale del sistema; il DB e' in UTC."""
    return "-" if dt is None else dt.astimezone().strftime("%d/%m/%Y %H:%M")


def device_state(device: Device) -> str:
    if device.revoked_at is not None:
        return f"revocato il {_local(device.revoked_at)}"
    if device.consumed_at is None:
        return "chiave non ancora usata"
    return f"attivo dal {_local(device.consumed_at)}"


def format_table(devices: list[Device]) -> str:
    if not devices:
        return "Nessun dispositivo. Creane uno con: python -m app.devices new --person NOME"
    rows = [
        (
            str(d.id),
            d.person.name,
            d.label or "-",
            device_state(d),
            _local(d.last_seen_at),
        )
        for d in devices
    ]
    header = ("id", "persona", "etichetta", "stato", "ultimo accesso")
    widths = [max(len(r[i]) for r in (header, *rows)) for i in range(len(header))]
    lines = [
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))
        for row in (header, *rows)
    ]
    return "\n".join(lines)


def format_new_key(device: Device, key: str) -> str:
    who = device.person.name + (f" ({device.label})" if device.label else "")
    return (
        f"Dispositivo #{device.id} per {who}. Chiave:\n"
        f"\n"
        f"    {format_key(key)}\n"
        f"\n"
        f"Va inserita una volta sola nell'app, aperta dall'icona sulla schermata Home.\n"
        f"Non e' salvata in chiaro: se si perde, revoca il dispositivo e generane un'altra."
    )


# --- CLI -------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.devices", description="Dispositivi e chiavi monouso."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="genera una chiave monouso per una persona")
    new.add_argument("--person", required=True, help="nome come in `people` (es. Nonna)")
    new.add_argument("--label", default=None, help='etichetta, es. "iPhone di Nonna"')

    sub.add_parser("list", help="elenca i dispositivi e il loro stato")

    revoke = sub.add_parser("revoke", help="revoca un dispositivo (o una chiave mai usata)")
    revoke.add_argument("device_id", type=int)

    return parser


def run(argv: list[str], db: Session) -> str:
    """Esegue un comando e ritorna il testo da stampare. Solleva DeviceError sugli errori d'uso."""
    args = build_parser().parse_args(argv)
    if args.command == "new":
        device, key = create_device(db, args.person, args.label)
        return format_new_key(device, key)
    if args.command == "list":
        return format_table(list_devices(db))
    if args.command == "revoke":
        device = revoke_device(db, args.device_id, utcnow())
        return f"Dispositivo #{device.id} ({device.person.name}) revocato il {_local(device.revoked_at)}."
    raise AssertionError(args.command)


def main(argv: list[str] | None = None) -> int:
    try:
        with SessionLocal() as session:
            print(run(sys.argv[1:] if argv is None else argv, session))
    except DeviceError as err:
        print(f"Errore: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
