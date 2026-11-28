"""Modello dati della Dashboard Famiglia.

Dieci tabelle:
- Person   : membro della famiglia (seminato a mano, nessuna registrazione).
- Device   : telefono associato a una persona (Fase 3: chiavi monouso).
- Entry    : voce di stato/impegno ("palestra 19-20", "a casa"), adesso o programmata.
- Task     : compito condiviso con reminder, preso in carico da chi puo'.
- RecurringTask : modello di un compito che torna ogni settimana e genera
  da solo il suo Task del giorno (vedi app/reminders.py).
- PushSubscription : recapito per le notifiche di un telefono (Fase 4).
- WeeklySlot : programma fisso settimanale ("lunedi' 18-19 nuoto"), ricorrente.
- House, Booking (+ booking_participants), HouseProduct : le case di famiglia,
  chi ci va e quando, e la cambusa (Fase 7, docs/case.md).

Tutti i datetime sono UTC aware (vedi `UTCDateTime`). Due eccezioni: gli
orari di `WeeklySlot` e di `RecurringTask`, che sono ore locali ricorrenti e
non istanti, e le
date di `Booking`, che sono giorni interi (si prenota "dal 3 al 10", non
un'ora). Lo stato di una voce (in corso / futura / passata) non si salva: si
calcola dall'istante corrente. Dettagli e motivazioni in docs/modello-dati.md.
"""

from datetime import date, datetime, time

from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, String, Table, Text, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.clock import utcnow
from app.db import Base, UTCDateTime


class Person(Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    # Colore esadecimale (es. "#4F46E5") usato dalla board per riconoscere a colpo d'occhio.
    color: Mapped[str | None] = mapped_column(String(7))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Se valorizzato, solo questa persona inserisce le voci di chi e' gestito,
    # nemmeno l'interessato: la mamma per Sofia e Giorgia, che non usano l'app.
    # Vale solo per la creazione: modificare e cancellare una voce resta di
    # chi l'ha inserita (vedi routers/entries.py).
    managed_by_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"))
    # Proprietario delle case di famiglia (Nonno e Nonna, dal seed): solo una
    # prenotazione con un proprietario tra chi la crea o chi ci va puo' avere
    # la priorita' (Booking.is_priority). Controllato dal server, non dal client.
    is_house_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    entries: Mapped[list["Entry"]] = relationship(
        back_populates="person", foreign_keys="Entry.person_id"
    )


class Device(Base):
    """Un telefono di un membro della famiglia.

    Fase 3: `key_hash` e' l'hash della chiave monouso consegnata a mano; al
    primo uso viene consumata (`consumed_at`) e il dispositivo riceve un token
    persistente (`token_hash`) che lo identifica da li' in poi. In Fase 1 la
    tabella esiste ma e' vuota: serve a non cambiare schema piu' avanti.
    """

    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    label: Mapped[str | None] = mapped_column(String(80))
    key_hash: Mapped[str] = mapped_column(String(128), unique=True)
    token_hash: Mapped[str | None] = mapped_column(String(128), unique=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    person: Mapped[Person] = relationship()


class Entry(Base):
    """Voce di stato o impegno di una persona.

    `end_at` nullo = voce aperta ("sono a casa" senza sapere fino a quando).
    `is_available` = la persona e' impegnata in qualcosa ma resta disponibile
    per un compito (es. "a casa, sul divano").
    `is_variation` = chi la inserisce dichiara che e' una deviazione dal
    programma fisso di questa settimana (vedi `WeeklySlot`).
    """

    __tablename__ = "entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    label: Mapped[str] = mapped_column(String(120))
    # Luogo, se distinto dall'attivita' ("palestra" @ "via Roma"). Facoltativo.
    location: Mapped[str | None] = mapped_column(String(120))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    end_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    is_available: Mapped[bool] = mapped_column(Boolean, default=False)
    # Impostato a mano da chi crea la voce: nessun confronto automatico con
    # gli slot del programma fisso, di proposito (resta minimale).
    is_variation: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    person: Mapped[Person] = relationship(
        back_populates="entries", foreign_keys=[person_id]
    )
    created_by: Mapped[Person] = relationship(foreign_keys=[created_by_id])


class WeeklySlot(Base):
    """Un impegno fisso che si ripete ogni settimana ("lunedi' 18-19 nuoto").

    Non e' una voce: non ha una data, solo un giorno della settimana e un
    orario. Non genera voci in automatico e non viene confrontato con le voci:
    e' un promemoria di "come vanno di solito le cose", e chi inserisce una
    voce diversa dal solito lo segnala a mano con `Entry.is_variation`.

    Stesse regole di permesso delle voci: si crea per se' o per chi si
    gestisce, si modifica e cancella solo se la si e' inserita.
    """

    __tablename__ = "weekly_slots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    # 0 = lunedi' ... 6 = domenica, come `datetime.weekday()`.
    weekday: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(120))
    # `Time`, non `UTCDateTime`: "le 18:00 di ogni lunedi'" e' un orario
    # locale ricorrente (ora di casa, vedi FAMILY_TZ in app/reminders.py), non
    # un istante. Convertirlo in UTC lo farebbe slittare di un'ora al cambio
    # dell'ora legale, che e' esattamente cio' che un programma fisso non deve
    # fare. Entrambi facoltativi: "sabato: dai nonni" non ha un'ora.
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    person: Mapped[Person] = relationship(foreign_keys=[person_id])
    created_by: Mapped[Person] = relationship(foreign_keys=[created_by_id])


class RecurringTask(Base):
    """Un compito che torna ogni settimana ("lunedi' alle 8:30 portare Sofia a scuola").

    Non e' un compito: e' il modello da cui lo scheduler genera, nel giorno
    giusto, un `Task` normale (app/reminders.py). Una riga per giorno, come
    `WeeklySlot`: "lunedi' e giovedi'" sono due righe. Fiducia familiare come
    per i compiti: chiunque lo crea e lo cancella, e cancellarlo ferma solo le
    generazioni future, i compiti gia' generati restano.
    """

    __tablename__ = "recurring_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 0 = lunedi' ... 6 = domenica, come `WeeklySlot.weekday`.
    weekday: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    # Ore locali di casa, non istanti, per la stessa ragione di
    # `WeeklySlot.start_time`: "le 8:30 di ogni lunedi'" non deve slittare di
    # un'ora al cambio dell'ora legale. Diventano `due_at`/`remind_at` UTC solo
    # quando si genera il compito del giorno.
    due_time: Mapped[time] = mapped_column(Time)
    remind_time: Mapped[time | None] = mapped_column(Time)
    # Giorno locale dell'ultima generazione (o dell'ultima rinuncia, se l'ora
    # era gia' passata): e' cio' che impedisce di generare due volte lo stesso
    # giorno, a ogni giro dello scheduler come dopo un riavvio.
    last_generated_on: Mapped[date | None] = mapped_column(Date)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    created_by: Mapped[Person] = relationship(foreign_keys=[created_by_id])


class Task(Base):
    """Compito condiviso una tantum.

    `remind_at` e' l'istante in cui partira' la notifica broadcast (Fase 4);
    `due_at` e' quando il compito va fatto. Il claim scrive `claimed_by_id`
    e `claimed_at`; `done_at` chiude il compito. Un compito generato da un
    `RecurringTask` e' identico agli altri: `recurring_task_id` dice solo da
    quale modello viene.
    """

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    remind_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    claimed_by_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"))
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # "Promemoria gestito", non "notifica spedita": vale anche quando la
    # notifica non parte perche' il compito era gia' preso in carico o la
    # scadenza era passata (vedi app/reminders.py). E' cio' che impedisce di
    # riconsiderare lo stesso compito a ogni giro dello scheduler.
    reminded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # SET NULL: cancellare il modello non tocca i compiti gia' generati, che
    # restano compiti normali e si cancellano uno per uno.
    recurring_task_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_tasks.id", ondelete="SET NULL")
    )
    created_by_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    claimed_by: Mapped[Person | None] = relationship(foreign_keys=[claimed_by_id])
    created_by: Mapped[Person] = relationship(foreign_keys=[created_by_id])


class PushSubscription(Base):
    """Dove mandare le notifiche di un telefono.

    Appesa al dispositivo e non alla persona: cosi' la revoca della Fase 3
    spegne anche le notifiche senza codice in piu', e chi ha due telefoni
    riceve su entrambi. `endpoint` e' l'URL del push service (Apple, Google) e
    puo' superare i 255 caratteri, quindi Text.
    """

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh_key: Mapped[str] = mapped_column(String(128))
    auth_key: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    device: Mapped[Device] = relationship()


# --- Case di famiglia (Fase 7) --------------------------------------------


class House(Base):
    """Una casa di famiglia dove si va in vacanza.

    Fisse come le persone: le inserisce il seed, nessuna creazione dall'app.
    `slug` e' l'identificatore stabile ("casa-al-mare") per chi ne avesse
    bisogno fuori dal database; nell'API si usa l'id.
    """

    __tablename__ = "houses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True)


# Chi c'e' in una prenotazione: selezione libera di persone, non un nucleo
# fisso (a volte i nonni da soli, a volte tutta la famiglia, a volte uno).
# Cancellare la prenotazione cancella anche queste righe.
booking_participants = Table(
    "booking_participants",
    Base.metadata,
    Column("booking_id", ForeignKey("bookings.id", ondelete="CASCADE"), primary_key=True),
    Column("person_id", ForeignKey("people.id"), primary_key=True),
)


class Booking(Base):
    """Un soggiorno in una casa: chi, dove, da che giorno a che giorno.

    Le date sono `Date`, non istanti: si ragiona a giorni, weekend, mesi.
    `end_date` e' l'ultimo giorno di presenza, incluso (non un "checkout"):
    "dal 3 al 5" copre tre giorni. Una prenotazione non riserva niente in
    esclusiva: piu' prenotazioni possono coesistere sulla stessa casa negli
    stessi giorni, servono a sapere chi c'e'. `is_priority` la possono mettere
    solo le prenotazioni con un proprietario (Person.is_house_owner) tra il
    creatore o i partecipanti; quando si sovrappone a prenotazioni normali,
    chi le ha fatte riceve una notifica, e niente viene spostato o cancellato
    (vedi app/bookings.py e docs/case.md). Modifica e cancellazione solo di
    chi l'ha inserita (created_by_id), come le voci.
    """

    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    house_id: Mapped[int] = mapped_column(ForeignKey("houses.id"), index=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(200))
    is_priority: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    house: Mapped[House] = relationship()
    created_by: Mapped[Person] = relationship(foreign_keys=[created_by_id])
    participants: Mapped[list[Person]] = relationship(
        secondary=booking_participants, order_by=Person.id
    )

    @property
    def participant_ids(self) -> list[int]:
        """Per BookingOut: nell'API viaggiano gli id, i nomi li ha gia' il client."""
        return [person.id for person in self.participants]


class HouseProduct(Base):
    """Una voce della cambusa di una casa: "Carta igienica", "Acqua", "Pasta".

    Una checklist per casa, personalizzabile: i bisogni della casa in montagna (legna)
    non sono quelli della casa al mare (crema solare). Solo un check, nessuna
    quantita'. Il prodotto non sparisce quando viene spuntato: e' un
    promemoria che resta, per chi arriva (c'e' tutto?) e per chi parte (ho
    reintegrato?). Fiducia familiare come per i compiti: chiunque aggiunge,
    rinomina, spunta e toglie; `updated_by_id` dice solo chi e' stato l'ultimo.
    """

    __tablename__ = "house_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    house_id: Mapped[int] = mapped_column(ForeignKey("houses.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    is_checked: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"))
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    house: Mapped[House] = relationship()
    updated_by: Mapped[Person | None] = relationship(foreign_keys=[updated_by_id])
