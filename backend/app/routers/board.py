from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_person
from app.board import build_board
from app.clock import get_now
from app.db import get_db
from app.schemas import BoardOut

router = APIRouter(
    prefix="/api/board", tags=["board"], dependencies=[Depends(get_current_person)]
)


@router.get("", response_model=BoardOut)
def get_board(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> BoardOut:
    """Vista condivisa: per ogni persona stato, voce in corso e prossime voci; piu' i compiti aperti."""
    return build_board(db, now)
