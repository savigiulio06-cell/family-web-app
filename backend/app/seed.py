"""Inserisce i membri della famiglia e le case. Idempotente: aggiunge solo chi manca.

Uso (da backend/, dopo `alembic upgrade head`):
    python -m app.seed

Va rilanciato anche dopo un aggiornamento che aggiunge case o cambia chi e'
proprietario: per le persone gia' presenti allinea solo `is_house_owner`.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import House, Person

# (nome, colore, gestito da, proprietario delle case). Sofia e Giorgia non usano
# l'app e non ricevono una chiave: le loro voci le inserisce la mamma. Chi
# gestisce va elencato prima. Nonno e Nonna sono i proprietari delle case:
# solo le loro prenotazioni possono avere la priorita' (docs/case.md).
FAMILY: list[tuple[str, str, str | None, bool]] = [
    ("Luca", "#2563EB", None, False),
    ("Papà", "#16A34A", None, False),
    ("Mamma", "#DB2777", None, False),
    ("Nonno", "#D97706", None, True),
    ("Nonna", "#7C3AED", None, True),
    ("Sofia", "#0891B2", "Mamma", False),
    ("Giorgia", "#DC2626", "Mamma", False),
]

# (nome, slug). Le tre case vacanza. La casa di citta' non c'e' di
# proposito: e' la residenza, non si prenota.
HOUSES: list[tuple[str, str]] = [
    ("Casa al mare", "casa-al-mare"),
    ("Casa in collina", "casa-in-collina"),
    ("Casa in montagna", "casa-in-montagna"),
]


def seed_people(db: Session) -> list[str]:
    by_name = {p.name: p for p in db.scalars(select(Person))}
    added: list[str] = []
    for name, color, manager, is_owner in FAMILY:
        if name not in by_name:
            person = Person(
                name=name,
                color=color,
                managed_by_id=by_name[manager].id if manager else None,
                is_house_owner=is_owner,
            )
            db.add(person)
            db.flush()  # assegna l'id, serve a chi e' gestito da questa persona
            by_name[name] = person
            added.append(name)
        elif by_name[name].is_house_owner != is_owner:
            # Persona gia' inserita prima che esistessero le case: il flag
            # arriva da qui, senza toccare nient'altro della riga.
            by_name[name].is_house_owner = is_owner
    db.commit()
    return added


def seed_houses(db: Session) -> list[str]:
    existing = {h.slug for h in db.scalars(select(House))}
    added: list[str] = []
    for name, slug in HOUSES:
        if slug not in existing:
            db.add(House(name=name, slug=slug))
            added.append(name)
    db.commit()
    return added


if __name__ == "__main__":
    with SessionLocal() as session:
        people = seed_people(session)
        houses = seed_houses(session)
    print("Persone aggiunte:", ", ".join(people) if people else "nessuna (gia' presenti)")
    print("Case aggiunte:", ", ".join(houses) if houses else "nessuna (gia' presenti)")
