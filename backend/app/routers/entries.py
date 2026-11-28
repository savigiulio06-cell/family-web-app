from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.auth import CurrentPerson
from app.clock import get_now
from app.db import get_db
from app.models import Entry
from app.permissions import check_can_create_for, check_creator
from app.schemas import EntryCreate, EntryOut, EntryUpdate

router = APIRouter(prefix="/api/entries", tags=["entries"])

DEFAULT_WINDOW = timedelta(days=7)


def _check_interval(start_at: datetime, end_at: datetime | None) -> None:
    if end_at is not None and end_at <= start_at:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "La fine deve essere dopo l'inizio."
        )


def _get_entry_or_404(db: Session, entry_id: int) -> Entry:
    entry = db.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voce non trovata.")
    return entry


@router.get("", response_model=list[EntryOut])
def list_entries(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    _: CurrentPerson,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    person_id: int | None = None,
) -> list[Entry]:
    """Voci che toccano la finestra [from, to]. Default: da adesso a 7 giorni, incluse le voci in corso."""
    from_ = from_ or now
    to = to or from_ + DEFAULT_WINDOW
    query = (
        select(Entry)
        .where(Entry.start_at <= to)
        .where(or_(Entry.end_at.is_(None), Entry.end_at >= from_))
        .order_by(Entry.start_at, Entry.id)
    )
    if person_id is not None:
        query = query.where(Entry.person_id == person_id)
    return list(db.scalars(query))


@router.post("", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def create_entry(
    payload: EntryCreate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    me: CurrentPerson,
) -> Entry:
    """Nuova voce: "adesso" (senza start_at) o programmata. Di chi chiama o di una persona che gestisce."""
    person_id = payload.person_id if payload.person_id is not None else me.id
    check_can_create_for(db, person_id, me)
    start_at = payload.start_at or now
    _check_interval(start_at, payload.end_at)

    entry = Entry(
        person_id=person_id,
        label=payload.label,
        location=payload.location or None,
        start_at=start_at,
        end_at=payload.end_at,
        is_available=payload.is_available,
        is_variation=payload.is_variation,
        created_by_id=me.id,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@router.patch("/{entry_id}", response_model=EntryOut)
def update_entry(
    entry_id: int,
    payload: EntryUpdate,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> Entry:
    """Modifica parziale. Solo chi ha inserito la voce puo' modificarla."""
    entry = _get_entry_or_404(db, entry_id)
    check_creator(entry, me)
    if payload.label is not None:
        entry.label = payload.label
    if payload.location is not None:
        entry.location = payload.location or None
    if payload.start_at is not None:
        entry.start_at = payload.start_at
    if payload.clear_end:
        entry.end_at = None
    elif payload.end_at is not None:
        entry.end_at = payload.end_at
    if payload.is_available is not None:
        entry.is_available = payload.is_available
    if payload.is_variation is not None:
        entry.is_variation = payload.is_variation
    _check_interval(entry.start_at, entry.end_at)
    db.commit()
    db.refresh(entry)
    return entry


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: int,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> Response:
    """Solo chi ha inserito la voce puo' cancellarla."""
    entry = _get_entry_or_404(db, entry_id)
    check_creator(entry, me)
    db.delete(entry)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
