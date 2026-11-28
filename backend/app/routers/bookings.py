"""Prenotazioni delle case: chi va dove, da che giorno a che giorno.

Non esclusive: nessun controllo di sovrapposizione blocca niente. La
priorita' dei proprietari (Person.is_house_owner) e' una segnalazione via
push a chi ha gia' prenotato gli stessi giorni, non uno spostamento
automatico (app/bookings.py). Permessi in app/permissions.py: si aggiunge
chiunque sia attivo, persone gestite comprese, si modifica e cancella solo
cio' che si e' inserito. Vedi docs/case.md.
"""

from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentPerson
from app.bookings import notify_overlaps
from app.clock import get_now
from app.db import get_db
from app.models import Booking, Person
from app.permissions import check_can_add_participant, check_creator
from app.push import Sender, get_sender
from app.reminders import FAMILY_TZ
from app.routers.houses import get_house_or_404
from app.schemas import BookingCreate, BookingOut, BookingUpdate

router = APIRouter(prefix="/api/bookings", tags=["bookings"])

# Senza `to`: un anno, che e' quanto il calendario dell'app lascia scorrere.
DEFAULT_WINDOW = timedelta(days=365)


def _check_dates(start_date: date, end_date: date) -> None:
    # Uguali va bene: una prenotazione di un giorno solo.
    if end_date < start_date:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "L'ultimo giorno non puo' precedere il primo.",
        )


def _check_priority(is_priority: bool, me: Person, participants: list[Person]) -> None:
    """La priorita' solo se un proprietario e' tra chi prenota o chi ci va.

    Controllato qui e non nel client: e' l'unico punto che decide chi puo'
    far partire la notifica "i nonni verranno anche loro".
    """
    if not is_priority:
        return
    if me.is_house_owner or any(p.is_house_owner for p in participants):
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "La priorita' e' riservata alle prenotazioni dei proprietari della casa.",
    )


def _load_participants(
    db: Session, person_ids: list[int], me: Person, already: set[int] = frozenset()
) -> list[Person]:
    """Le persone da mettere in prenotazione, senza doppioni, con i permessi controllati.

    `already` sono i partecipanti gia' presenti in modifica: chi c'era resta
    senza ricontrollo, cosi' una persona disattivata nel frattempo non blocca
    la correzione di una data.
    """
    unique = list(dict.fromkeys(person_ids))
    for person_id in unique:
        if person_id not in already:
            check_can_add_participant(db, person_id, me)
    return [db.get(Person, person_id) for person_id in unique]


def _get_booking_or_404(db: Session, booking_id: int) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prenotazione non trovata.")
    return booking


@router.get("", response_model=list[BookingOut])
def list_bookings(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    _: CurrentPerson,
    house_id: int | None = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> list[Booking]:
    """Prenotazioni che toccano i giorni [from, to], di tutte le case o di una. Default: da oggi a un anno."""
    from_ = from_ or now.astimezone(FAMILY_TZ).date()
    to = to or from_ + DEFAULT_WINDOW
    query = (
        select(Booking)
        .options(selectinload(Booking.participants))
        .where(Booking.start_date <= to, Booking.end_date >= from_)
        .order_by(Booking.start_date, Booking.end_date, Booking.id)
    )
    if house_id is not None:
        query = query.where(Booking.house_id == house_id)
    return list(db.scalars(query))


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: BookingCreate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    me: CurrentPerson,
) -> Booking:
    """Nuova prenotazione. Se si sovrappone a una prioritaria, o lo e' lei, parte la segnalazione."""
    get_house_or_404(db, payload.house_id)
    _check_dates(payload.start_date, payload.end_date)
    participants = _load_participants(db, payload.participant_ids, me)
    _check_priority(payload.is_priority, me, participants)

    booking = Booking(
        house_id=payload.house_id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        note=payload.note or None,
        is_priority=payload.is_priority,
        participants=participants,
        created_by_id=me.id,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    # Dopo il commit: se l'invio fallisse la prenotazione e' comunque salvata.
    notify_overlaps(db, booking, me, send, now)
    return booking


@router.patch("/{booking_id}", response_model=BookingOut)
def update_booking(
    booking_id: int,
    payload: BookingUpdate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    me: CurrentPerson,
) -> Booking:
    """Modifica parziale. Solo chi ha inserito la prenotazione.

    La segnalazione riparte solo se cambia qualcosa che conta per le
    sovrapposizioni (casa, giorni, priorita'): correggere la nota o
    aggiungere una persona non deve svegliare nessuno.
    """
    booking = _get_booking_or_404(db, booking_id)
    check_creator(booking, me, what="le prenotazioni")
    before = (booking.house_id, booking.start_date, booking.end_date, booking.is_priority)

    if payload.house_id is not None:
        get_house_or_404(db, payload.house_id)
        booking.house_id = payload.house_id
    if payload.start_date is not None:
        booking.start_date = payload.start_date
    if payload.end_date is not None:
        booking.end_date = payload.end_date
    if payload.note is not None:
        booking.note = payload.note or None
    if payload.is_priority is not None:
        booking.is_priority = payload.is_priority
    if payload.participant_ids is not None:
        booking.participants = _load_participants(
            db, payload.participant_ids, me, already=set(booking.participant_ids)
        )
    _check_dates(booking.start_date, booking.end_date)
    _check_priority(booking.is_priority, me, booking.participants)
    db.commit()
    db.refresh(booking)

    after = (booking.house_id, booking.start_date, booking.end_date, booking.is_priority)
    if after != before:
        notify_overlaps(db, booking, me, send, now)
    return booking


@router.delete("/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(
    booking_id: int,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> Response:
    """Solo chi ha inserito la prenotazione. Nessuna notifica: sparisce dal calendario e basta."""
    booking = _get_booking_or_404(db, booking_id)
    check_creator(booking, me, what="le prenotazioni")
    db.delete(booking)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
