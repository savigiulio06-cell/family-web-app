"""Costruzione della vista "board": per ogni persona, cosa fa adesso e dopo."""

from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Entry, Person, Task
from app.schemas import BoardOut, BoardPerson, EntryOut, PersonOut, PersonStatus, TaskOut

UPCOMING_LIMIT = 3


def status_of(current: Entry | None) -> PersonStatus:
    if current is None:
        return "free"
    return "available" if current.is_available else "busy"


def build_board(db: Session, now: datetime) -> BoardOut:
    people = db.scalars(
        select(Person).where(Person.is_active.is_(True)).order_by(Person.id)
    ).all()

    # Una sola query: tutte le voci non ancora finite, in ordine di inizio.
    live_entries = db.scalars(
        select(Entry)
        .where(or_(Entry.end_at.is_(None), Entry.end_at > now))
        .order_by(Entry.start_at, Entry.id)
    ).all()

    by_person: dict[int, list[Entry]] = {p.id: [] for p in people}
    for entry in live_entries:
        if entry.person_id in by_person:
            by_person[entry.person_id].append(entry)

    rows: list[BoardPerson] = []
    for person in people:
        entries = by_person[person.id]
        started = [e for e in entries if e.start_at <= now]
        # Se piu' voci sono in corso (es. una aperta di ieri e una di oggi),
        # vince quella iniziata piu' di recente.
        current = started[-1] if started else None
        upcoming = [e for e in entries if e.start_at > now][:UPCOMING_LIMIT]
        rows.append(
            BoardPerson(
                person=PersonOut.model_validate(person),
                status=status_of(current),
                current=EntryOut.model_validate(current) if current else None,
                upcoming=[EntryOut.model_validate(e) for e in upcoming],
            )
        )

    open_tasks = db.scalars(
        select(Task).where(Task.done_at.is_(None)).order_by(Task.due_at, Task.id)
    ).all()

    return BoardOut(
        now=now,
        people=rows,
        open_tasks=[TaskOut.model_validate(t) for t in open_tasks],
    )
