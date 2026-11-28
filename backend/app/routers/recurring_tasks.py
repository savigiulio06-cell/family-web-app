"""Compiti ricorrenti: i modelli da cui lo scheduler genera i compiti del giorno.

Fiducia familiare come sui compiti: chiunque sia attivo crea e cancella,
nessun controllo su chi l'ha inserito. Niente PATCH, come per i compiti: per
cambiare giorno o orario si cancella e si ricrea. La generazione vera sta in
app/reminders.py (`generate_recurring_tasks`); creare un modello non crea
subito il compito, lo fa lo scheduler entro un giro.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentPerson
from app.db import get_db
from app.models import RecurringTask
from app.schemas import RecurringTaskCreate, RecurringTaskOut

router = APIRouter(prefix="/api/recurring-tasks", tags=["recurring-tasks"])


@router.get("", response_model=list[RecurringTaskOut])
def list_recurring_tasks(
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> list[RecurringTask]:
    """Tutti i compiti ricorrenti, in ordine di giorno e ora."""
    return list(
        db.scalars(
            select(RecurringTask).order_by(
                RecurringTask.weekday, RecurringTask.due_time, RecurringTask.id
            )
        )
    )


@router.post("", response_model=RecurringTaskOut, status_code=status.HTTP_201_CREATED)
def create_recurring_task(
    payload: RecurringTaskCreate,
    db: Annotated[Session, Depends(get_db)],
    me: CurrentPerson,
) -> RecurringTask:
    """Nuovo compito ricorrente. Nessuna notifica qui: parte quando nasce il compito."""
    if payload.remind_time is not None and payload.remind_time > payload.due_time:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Il promemoria deve precedere la scadenza.",
        )
    template = RecurringTask(
        weekday=payload.weekday,
        title=payload.title,
        notes=payload.notes,
        due_time=payload.due_time,
        remind_time=payload.remind_time,
        created_by_id=me.id,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


@router.delete("/{recurring_task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring_task(
    recurring_task_id: int,
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> Response:
    """Ferma le generazioni future. I compiti gia' generati restano (ON DELETE SET NULL)."""
    template = db.get(RecurringTask, recurring_task_id)
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Compito ricorrente non trovato.")
    db.delete(template)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
