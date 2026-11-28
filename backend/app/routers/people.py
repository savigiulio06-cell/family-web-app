from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_person
from app.db import get_db
from app.models import Person
from app.schemas import PersonOut

router = APIRouter(
    prefix="/api/people", tags=["people"], dependencies=[Depends(get_current_person)]
)


@router.get("", response_model=list[PersonOut])
def list_people(db: Annotated[Session, Depends(get_db)]) -> list[Person]:
    """Membri attivi della famiglia. Le persone si aggiungono con lo script di seed."""
    return list(
        db.scalars(select(Person).where(Person.is_active.is_(True)).order_by(Person.id))
    )
