"""Prenotazioni delle case: sovrapposizioni e chi avvisare.

Una prenotazione non riserva niente in esclusiva, quindi qui non si blocca
mai nessuno: si decide solo *chi viene a saperlo* quando due prenotazioni
sulla stessa casa si toccano e una delle due ha la priorita' dei proprietari.
Il confronto vero avviene fuori dall'app (una telefonata); nessuna
prenotazione viene spostata o cancellata da qui. Disegno in docs/case.md.

Come app/reminders.py: nessun orologio e nessuna rete, l'istante e il
`Sender` arrivano dal chiamante (il router), cosi' i test verificano tutto
con l'invio finto di conftest.py.
"""

import logging
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Booking, Person
from app.push import Sender
from app.reminders import broadcast, subscriptions_for_person

log = logging.getLogger(__name__)

# Mesi abbreviati come li scrive la famiglia: "dal 3 al 10 ago".
MONTHS = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


def period_text(start: date, end: date) -> str:
    """"il 3 ago", "dal 3 al 10 ago", "dal 28 lug al 3 ago".

    Senza anno: e' un testo di notifica, e una prenotazione fatta a dicembre
    per agosto e' comunque "il prossimo agosto". Il calendario nell'app ha
    l'anno per esteso.
    """
    if start == end:
        return f"il {start.day} {MONTHS[start.month - 1]}"
    if (start.year, start.month) == (end.year, end.month):
        return f"dal {start.day} al {end.day} {MONTHS[end.month - 1]}"
    return f"dal {start.day} {MONTHS[start.month - 1]} al {end.day} {MONTHS[end.month - 1]}"


def names_text(people: list[Person]) -> str:
    """"Nonno e Nonna", "Mamma, Papà e Luca"."""
    names = [p.name for p in people]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " e " + names[-1]


def overlapping_bookings(db: Session, booking: Booking, *, priority: bool) -> list[Booking]:
    """Le altre prenotazioni della stessa casa che toccano gli stessi giorni.

    Entrambi gli estremi inclusi: "dal 3 al 5" e "dal 5 al 8" si toccano il 5.
    `priority` sceglie quali cercare: quelle normali (per avvisarle di una
    prioritaria) o quelle prioritarie (per avvisare chi prenota sopra).
    """
    return list(
        db.scalars(
            select(Booking)
            .options(selectinload(Booking.participants))
            .where(
                Booking.house_id == booking.house_id,
                Booking.id != booking.id,
                Booking.is_priority.is_(priority),
                Booking.start_date <= booking.end_date,
                Booking.end_date >= booking.start_date,
            )
            .order_by(Booking.start_date, Booking.id)
        )
    )


def _people_of(booking: Booking) -> set[int]:
    """Chi ha a che fare con una prenotazione: chi l'ha inserita e chi ci va."""
    return {booking.created_by_id, *(p.id for p in booking.participants)}


def _send_to(db: Session, person_ids: set[int], payload: dict, send: Sender, now) -> int:
    subscriptions = [
        s for person_id in sorted(person_ids) for s in subscriptions_for_person(db, person_id)
    ]
    return broadcast(db, payload, send, now, subscriptions)


def notify_overlaps(db: Session, booking: Booking, me: Person, send: Sender, now) -> int:
    """Dopo il commit di una prenotazione nuova o spostata. Ritorna i telefoni avvisati.

    Due versi, mai un blocco:

    - la prenotazione e' **prioritaria** (i nonni): chi ha una prenotazione
      normale sovrapposta (creatore e partecipanti) viene avvisato, una
      notifica per prenotazione sovrapposta, cosi' il testo dice quale. Chi
      sta facendo l'operazione e' escluso: e' la sua azione, non una novita';
    - la prenotazione e' **normale** e sopra c'e' gia' una prioritaria: chi
      ha appena prenotato (creatore compreso, e' per lui) e chi ci va vengono
      avvisati che i proprietari ci saranno. Cosi' nessuno prenota senza
      saperlo, anche se non ha guardato il calendario.

    Lo stesso `tag` per la stessa coppia di prenotazioni: se le date vengono
    corrette due volte, sulla schermata di blocco resta una notifica sola.
    """
    house = booking.house.name
    sent = 0
    if booking.is_priority:
        for other in overlapping_bookings(db, booking, priority=False):
            recipients = _people_of(other) - {me.id}
            if not recipients:
                continue
            payload = {
                "title": f"Prenotazione prioritaria a {house}",
                "body": (
                    f"{names_text(booking.participants)} {period_text(booking.start_date, booking.end_date)}: "
                    f"si sovrappone alla tua prenotazione {period_text(other.start_date, other.end_date)}."
                ),
                "url": "/#case",
                "tag": f"booking-{booking.id}-over-{other.id}",
            }
            sent += _send_to(db, recipients, payload, send, now)
            log.info(
                "prenotazione prioritaria %s sovrapposta a %s: avvisate %s persone",
                booking.id, other.id, len(recipients),
            )
    else:
        recipients = _people_of(booking)
        for other in overlapping_bookings(db, booking, priority=True):
            payload = {
                "title": f"Attenzione: prenotazione prioritaria a {house}",
                "body": (
                    f"C'e' gia' una prenotazione prioritaria di {names_text(other.participants)} "
                    f"{period_text(other.start_date, other.end_date)}, sovrapposta alla tua "
                    f"{period_text(booking.start_date, booking.end_date)}."
                ),
                "url": "/#case",
                "tag": f"booking-{booking.id}-under-{other.id}",
            }
            sent += _send_to(db, recipients, payload, send, now)
            log.info(
                "prenotazione %s sotto la prioritaria %s: avvisate %s persone",
                booking.id, other.id, len(recipients),
            )
    return sent
