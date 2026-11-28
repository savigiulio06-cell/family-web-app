"""Chi puo' fare cosa su voci, programma fisso e prenotazioni delle case.

Le regole stanno qui e in nessun altro posto, perche' valgono uguali per
`routers/entries.py`, `routers/weekly_slots.py` e `routers/bookings.py`:

- si *crea* per se' o per chi si gestisce (Person.managed_by_id);
- in una prenotazione si *aggiunge* chiunque sia attivo, persone gestite
  comprese: portare Sofia e Giorgia in una casa non e' scrivere al posto loro;
- si *modifica e cancella* solo cio' che si e' inserito (created_by_id).

Sui compiti (anche ricorrenti) e sulla cambusa invece vale la fiducia
familiare (chiunque prende, rilascia, chiude, spunta, cancella), quindi non
passano di qui.
"""

from typing import Protocol

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import Person


class Created(Protocol):
    """Qualunque riga che ricordi chi l'ha inserita (Entry, WeeklySlot, Booking)."""

    created_by_id: int


def check_creator(item: Created, me: Person, what: str = "le voci") -> None:
    """403 se non sono io ad aver inserito la riga.

    Conta chi l'ha inserita, non di chi e': se la mamma crea una voce per una
    persona gestita, solo la mamma puo' modificarla o cancellarla.
    """
    if item.created_by_id != me.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, f"Puoi modificare solo {what} inserite da te."
        )


def check_can_create_for(
    db: Session, person_id: int, me: Person, what: str = "voci"
) -> None:
    """403 se non posso inserire qualcosa a nome di `person_id`.

    Le voci di una persona gestita (Sofia e Giorgia, gestite dalla mamma) le
    inserisce solo chi la gestisce, non lei stessa; quelle di tutti gli altri
    solo la persona stessa. Una persona inesistente riceve lo stesso 403:
    niente 500 da foreign key, e nessun indizio su quali id esistono.
    """
    person = me if person_id == me.id else db.get(Person, person_id)
    if person is None:
        allowed = False
    elif person.managed_by_id is not None:
        allowed = person.managed_by_id == me.id
    else:
        allowed = person.id == me.id
    if not allowed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Puoi inserire {what} solo per te o per chi gestisci.",
        )


def check_can_add_participant(db: Session, person_id: int, me: Person) -> None:
    """403 se non posso mettere `person_id` tra i partecipanti di una prenotazione.

    Piu' larga di `check_can_create_for`: una prenotazione e' di piu' persone
    insieme, quindi chiunque puo' aggiungere chiunque sia attivo (Luca
    prenota per se' e per i genitori), anche Sofia e Giorgia senza gestirle. Una
    persona inesistente o disattivata riceve lo stesso 403, come sopra.
    """
    person = me if person_id == me.id else db.get(Person, person_id)
    if person is None or not person.is_active:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Puoi aggiungere solo persone della famiglia ancora attive.",
        )
