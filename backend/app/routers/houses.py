"""Le case di famiglia e la cambusa di ciascuna.

Le case sono fisse (seed), come le persone. La cambusa e' una checklist per
casa con la fiducia familiare dei compiti: chiunque aggiunge, rinomina,
spunta e toglie un prodotto, senza controlli di proprieta'. Nessuna
notifica. Le prenotazioni stanno in routers/bookings.py. Vedi docs/case.md.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentPerson
from app.clock import get_now
from app.db import get_db
from app.models import House, HouseProduct
from app.schemas import HouseOut, HouseProductCreate, HouseProductOut, HouseProductUpdate

router = APIRouter(prefix="/api/houses", tags=["houses"])


def get_house_or_404(db: Session, house_id: int) -> House:
    house = db.get(House, house_id)
    if house is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Casa non trovata.")
    return house


def _get_product_or_404(db: Session, house_id: int, product_id: int) -> HouseProduct:
    product = db.get(HouseProduct, product_id)
    if product is None or product.house_id != house_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prodotto non trovato.")
    return product


@router.get("", response_model=list[HouseOut])
def list_houses(db: Annotated[Session, Depends(get_db)], _: CurrentPerson) -> list[House]:
    """Le case prenotabili, in ordine di id. Si aggiungono con lo script di seed."""
    return list(db.scalars(select(House).order_by(House.id)))


@router.get("/{house_id}/products", response_model=list[HouseProductOut])
def list_products(
    house_id: int,
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> list[HouseProduct]:
    """La cambusa di una casa, nell'ordine in cui e' stata scritta."""
    get_house_or_404(db, house_id)
    return list(
        db.scalars(
            select(HouseProduct)
            .where(HouseProduct.house_id == house_id)
            .order_by(HouseProduct.id)
        )
    )


@router.post(
    "/{house_id}/products", response_model=HouseProductOut, status_code=status.HTTP_201_CREATED
)
def create_product(
    house_id: int,
    payload: HouseProductCreate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    me: CurrentPerson,
) -> HouseProduct:
    """Nuovo prodotto in lista, non ancora spuntato."""
    get_house_or_404(db, house_id)
    product = HouseProduct(
        house_id=house_id, name=payload.name, updated_by_id=me.id, updated_at=now
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.patch("/{house_id}/products/{product_id}", response_model=HouseProductOut)
def update_product(
    house_id: int,
    product_id: int,
    payload: HouseProductUpdate,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    me: CurrentPerson,
) -> HouseProduct:
    """Rinomina e/o spunta. Chiunque, come sui compiti: la cambusa e' di tutti."""
    product = _get_product_or_404(db, house_id, product_id)
    if payload.name is not None:
        product.name = payload.name
    if payload.is_checked is not None:
        product.is_checked = payload.is_checked
    product.updated_by_id = me.id
    product.updated_at = now
    db.commit()
    db.refresh(product)
    return product


@router.delete("/{house_id}/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(
    house_id: int,
    product_id: int,
    db: Annotated[Session, Depends(get_db)],
    _: CurrentPerson,
) -> Response:
    """Toglie il prodotto dalla lista. Chiunque."""
    product = _get_product_or_404(db, house_id, product_id)
    db.delete(product)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
