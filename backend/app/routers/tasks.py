from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import reminders
from app.auth import CurrentPerson
from app.clock import get_now
from app.db import get_db
from app.models import Task
from app.push import Sender, get_sender
from app.schemas import TaskCreate, TaskOut

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _get_task_or_404(db: Session, task_id: int) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Compito non trovato.")
    return task


def _notify_all(
    db: Session, send: Sender, now: datetime, task: Task, event: str, title: str, body: str
) -> None:
    """Broadcast di un evento del compito, sempre *dopo* il commit.

    Se l'invio fallisse il compito e' comunque salvato. I tag distinguono gli
    eventi dello stesso compito (nuovo / preso / fatto) dal promemoria dello
    scheduler (`task-<id>`): non devono sostituirsi a vicenda sulla schermata
    di blocco.
    """
    reminders.broadcast(
        db,
        {"title": title, "body": body, "url": "/", "tag": f"task-{task.id}-{event}"},
        send,
        now,
    )


@router.get("", response_model=list[TaskOut])
def list_tasks(
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
    include_done: bool = False,
) -> list[Task]:
    """Compiti aperti in ordine di scadenza (anche quelli scaduti ma non fatti)."""
    query = select(Task).order_by(Task.due_at, Task.id)
    if not include_done:
        query = query.where(Task.done_at.is_(None))
    return list(db.scalars(query))


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    me: CurrentPerson,
) -> Task:
    """Nuovo compito. Tutti i telefoni lo vengono a sapere subito, promemoria o no."""
    if payload.remind_at is not None and payload.remind_at > payload.due_at:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Il promemoria deve precedere la scadenza.",
        )
    task = Task(
        title=payload.title,
        notes=payload.notes,
        due_at=payload.due_at,
        remind_at=payload.remind_at,
        created_by_id=me.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    # Stessa notifica di un compito generato da un modello ricorrente.
    reminders.broadcast(db, reminders.new_task_notification(task), send, now)
    return task


@router.post("/{task_id}/claim", response_model=TaskOut)
def claim_task(
    task_id: int,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    me: CurrentPerson,
) -> Task:
    """"Ci vado io". Risponde 409 se qualcun altro l'ha gia' preso: e' il punto del claim."""
    task = _get_task_or_404(db, task_id)
    if task.done_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Compito gia' completato.")
    if task.claimed_by_id is not None and task.claimed_by_id != me.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Qualcun altro se n'e' gia' preso carico."
        )
    if task.claimed_by_id is None:
        task.claimed_by_id = me.id
        task.claimed_at = now
        db.commit()
        db.refresh(task)
        # Solo al primo claim: ripetere il tap non deve rimandare niente.
        _notify_all(db, send, now, task, "claim", task.title, f"se ne occupa {me.name}")
    return task


@router.post("/{task_id}/unclaim", response_model=TaskOut)
def unclaim_task(
    task_id: int,
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> Task:
    """Rilascia il compito. Chiunque puo' farlo (es. correggere un tap sbagliato)."""
    task = _get_task_or_404(db, task_id)
    if task.done_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Compito gia' completato.")
    task.claimed_by_id = None
    task.claimed_at = None
    db.commit()
    db.refresh(task)
    return task


@router.post("/{task_id}/done", response_model=TaskOut)
def complete_task(
    task_id: int,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    send: Annotated[Sender, Depends(get_sender)],
    me: CurrentPerson,
) -> Task:
    """Segna fatto. Se nessuno l'aveva preso in carico, lo attribuisce a chi lo chiude."""
    task = _get_task_or_404(db, task_id)
    if task.done_at is None:
        if task.claimed_by_id is None:
            task.claimed_by_id = me.id
            task.claimed_at = now
        task.done_at = now
        db.commit()
        db.refresh(task)
        # `claimed_by` e' sempre valorizzato qui: o lo era gia', o e' appena
        # stato attribuito a chi chiude.
        _notify_all(
            db, send, now, task, "done", task.title, f"fatto da {task.claimed_by.name}"
        )
    return task


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> Response:
    task = _get_task_or_404(db, task_id)
    db.delete(task)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
