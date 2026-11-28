"""Programma fisso settimanale: gli impegni che si ripetono ogni settimana.

Stesse regole di permesso delle voci (app/permissions.py): si crea per se' o
per chi si gestisce, si modifica e cancella solo cio' che si e' inserito.
Nessun legame automatico con le voci: chi devia dal programma lo dichiara a
mano con `Entry.is_variation`.
"""

from datetime import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentPerson
from app.db import get_db
from app.models import WeeklySlot
from app.permissions import check_can_create_for, check_creator
from app.schemas import WeeklySlotCreate, WeeklySlotOut, WeeklySlotUpdate

router = APIRouter(prefix="/api/weekly-slots", tags=["weekly-slots"])


def _check_times(start_time: time | None, end_time: time | None) -> None:
    if start_time is not None and end_time is not None and end_time <= start_time:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "La fine deve essere dopo l'inizio."
        )


def _get_slot_or_404(db: Session, slot_id: int) -> WeeklySlot:
    slot = db.get(WeeklySlot, slot_id)
    if slot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Impegno fisso non trovato.")
    return slot


@router.get("", response_model=list[WeeklySlotOut])
def list_slots(
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
    person_id: int | None = None,
) -> list[WeeklySlot]:
    """Tutti gli impegni fissi, in ordine di giorno e ora; filtro facoltativo per persona."""
    query = select(WeeklySlot).order_by(
        WeeklySlot.weekday, WeeklySlot.start_time, WeeklySlot.id
    )
    if person_id is not None:
        query = query.where(WeeklySlot.person_id == person_id)
    return list(db.scalars(query))


@router.post("", response_model=WeeklySlotOut, status_code=status.HTTP_201_CREATED)
def create_slot(
    payload: WeeklySlotCreate,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> WeeklySlot:
    """Nuovo impegno fisso, di chi chiama o di una persona che gestisce."""
    person_id = payload.person_id if payload.person_id is not None else me.id
    check_can_create_for(db, person_id, me, what="impegni fissi")
    _check_times(payload.start_time, payload.end_time)

    slot = WeeklySlot(
        person_id=person_id,
        weekday=payload.weekday,
        label=payload.label,
        location=payload.location or None,
        start_time=payload.start_time,
        end_time=payload.end_time,
        created_by_id=me.id,
    )
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return slot


@router.patch("/{slot_id}", response_model=WeeklySlotOut)
def update_slot(
    slot_id: int,
    payload: WeeklySlotUpdate,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> WeeklySlot:
    """Modifica parziale. Solo chi ha inserito l'impegno puo' modificarlo."""
    slot = _get_slot_or_404(db, slot_id)
    check_creator(slot, me, what="gli impegni fissi")
    if payload.weekday is not None:
        slot.weekday = payload.weekday
    if payload.label is not None:
        slot.label = payload.label
    if payload.location is not None:
        slot.location = payload.location or None
    if payload.clear_times:
        slot.start_time = None
        slot.end_time = None
    else:
        if payload.start_time is not None:
            slot.start_time = payload.start_time
        if payload.end_time is not None:
            slot.end_time = payload.end_time
    _check_times(slot.start_time, slot.end_time)
    db.commit()
    db.refresh(slot)
    return slot


@router.delete("/{slot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_slot(
    slot_id: int,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> Response:
    """Solo chi ha inserito l'impegno puo' cancellarlo."""
    slot = _get_slot_or_404(db, slot_id)
    check_creator(slot, me, what="gli impegni fissi")
    db.delete(slot)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
