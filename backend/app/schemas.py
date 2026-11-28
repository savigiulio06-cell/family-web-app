"""Schemi Pydantic: cio' che entra ed esce dalle API.

Tutti i datetime in ingresso devono essere timezone-aware (es. "...Z" o
"+02:00"): un orario senza fuso e' ambiguo e viene rifiutato con 422.
"""

from datetime import date, datetime, time
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.security import normalize_key


class PersonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: str | None
    is_active: bool
    # Chi inserisce le voci di questa persona al posto suo; null = lei stessa.
    managed_by_id: int | None
    # Proprietario delle case (Nonno e Nonna): puo' mettere la priorita' a
    # una prenotazione. Il frontend lo usa per mostrare la casella.
    is_house_owner: bool


# --- Accesso (Fase 3) ------------------------------------------------------


class RedeemIn(BaseModel):
    # Chiave monouso come scritta dalla persona: minuscole, spazi e trattini
    # sono tollerati. Dopo la validazione e' normalizzata (16 simboli).
    key: str = Field(examples=["K7PM-3RWX-9HQD-T2FZ"])

    @field_validator("key")
    @classmethod
    def _normalize(cls, value: str) -> str:
        key = normalize_key(value)
        if key is None:
            raise ValueError("la chiave deve avere 16 lettere o cifre")
        return key


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str | None


class RedeemOut(BaseModel):
    # Il token viaggia in chiaro solo qui, una volta: il server ne tiene l'hash.
    token: str
    person: PersonOut
    device: DeviceOut


# --- Voci di stato/impegno -------------------------------------------------


def _strip_nonempty(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("il testo non puo' essere vuoto")
    return value


def _strip(value: str | None) -> str | None:
    return value.strip() if value is not None else None


class EntryCreate(BaseModel):
    # Di chi e' la voce. Se assente e' di chi chiama. Per una persona gestita
    # (Person.managed_by_id) solo chi la gestisce puo' crearla; altrimenti 403.
    person_id: int | None = None
    label: str = Field(max_length=120, examples=["palestra", "a casa, sul divano"])
    # Facoltativo; un testo vuoto equivale a nessun luogo.
    location: str | None = Field(default=None, max_length=120, examples=["via Roma 12"])
    # Se assente, la voce inizia adesso.
    start_at: AwareDatetime | None = None
    # Se assente, la voce resta aperta finche' non viene chiusa o sostituita.
    end_at: AwareDatetime | None = None
    is_available: bool = False
    # Dichiarata a mano da chi inserisce: "questa settimana non e' come al
    # solito" (vedi WeeklySlot). Nessun confronto automatico con il programma.
    is_variation: bool = False

    _label = field_validator("label")(_strip_nonempty)
    _location = field_validator("location")(_strip)


class EntryUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    # null = invariato; "" = toglie il luogo.
    location: str | None = Field(default=None, max_length=120)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    # True per riaprire una voce (toglie la fine). Ha precedenza su end_at.
    clear_end: bool = False
    is_available: bool | None = None
    is_variation: bool | None = None

    _label = field_validator("label")(_strip_nonempty)
    _location = field_validator("location")(_strip)


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    person_id: int
    label: str
    location: str | None
    start_at: datetime
    end_at: datetime | None
    is_available: bool
    is_variation: bool
    created_by_id: int
    created_at: datetime
    updated_at: datetime


# --- Programma fisso settimanale -------------------------------------------
#
# Gli orari sono `time` locali senza fuso ("18:00"), non istanti: si ripetono
# ogni settimana all'ora di casa. E' l'unico punto dell'API che non parla UTC.


class WeeklySlotCreate(BaseModel):
    # Come per le voci: assente = di chi chiama; per una persona gestita solo
    # chi la gestisce.
    person_id: int | None = None
    # 0 = lunedi' ... 6 = domenica.
    weekday: int = Field(ge=0, le=6, examples=[0])
    label: str = Field(max_length=120, examples=["nuoto", "dai nonni"])
    location: str | None = Field(default=None, max_length=120, examples=["piscina comunale"])
    start_time: time | None = Field(default=None, examples=["18:00"])
    end_time: time | None = Field(default=None, examples=["19:00"])

    _label = field_validator("label")(_strip_nonempty)
    _location = field_validator("location")(_strip)


class WeeklySlotUpdate(BaseModel):
    weekday: int | None = Field(default=None, ge=0, le=6)
    label: str | None = Field(default=None, max_length=120)
    # null = invariato; "" = toglie il luogo.
    location: str | None = Field(default=None, max_length=120)
    start_time: time | None = None
    end_time: time | None = None
    # True per togliere gli orari ("sabato: dai nonni", senza un'ora).
    clear_times: bool = False

    _label = field_validator("label")(_strip_nonempty)
    _location = field_validator("location")(_strip)


class WeeklySlotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    person_id: int
    weekday: int
    label: str
    location: str | None
    start_time: time | None
    end_time: time | None
    created_by_id: int
    created_at: datetime


# --- Compiti condivisi -----------------------------------------------------


class TaskCreate(BaseModel):
    title: str = Field(max_length=120, examples=["Andare a prendere le sorelle"])
    notes: str | None = Field(default=None, max_length=2000)
    due_at: AwareDatetime
    remind_at: AwareDatetime | None = None

    _title = field_validator("title")(_strip_nonempty)


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    notes: str | None
    due_at: datetime
    remind_at: datetime | None
    claimed_by_id: int | None
    claimed_at: datetime | None
    done_at: datetime | None
    # Il modello ricorrente da cui e' stato generato; null = creato a mano (o
    # modello poi cancellato).
    recurring_task_id: int | None
    created_by_id: int
    created_at: datetime


# --- Compiti ricorrenti ----------------------------------------------------
#
# Come il programma fisso: giorno della settimana e ore locali ("08:30"),
# senza fuso. Diventano istanti UTC solo nel compito generato.


class RecurringTaskCreate(BaseModel):
    # 0 = lunedi' ... 6 = domenica. Un giorno per riga: piu' giorni, piu' POST.
    weekday: int = Field(ge=0, le=6, examples=[0])
    title: str = Field(max_length=120, examples=["Portare Sofia e Giorgia a scuola"])
    notes: str | None = Field(default=None, max_length=2000)
    due_time: time = Field(examples=["08:30"])
    # Deve precedere due_time, come remind_at precede due_at (422 altrimenti).
    remind_time: time | None = Field(default=None, examples=["08:00"])

    _title = field_validator("title")(_strip_nonempty)


class RecurringTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    weekday: int
    title: str
    notes: str | None
    due_time: time
    remind_time: time | None
    last_generated_on: date | None
    created_by_id: int
    created_at: datetime


# --- Case: prenotazioni e cambusa (Fase 7) ---------------------------------
#
# Le date sono `date` pure ("2026-08-03"), non istanti: si prenota a giorni.
# `end_date` e' l'ultimo giorno di presenza, incluso.


class HouseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str


class BookingCreate(BaseModel):
    house_id: int
    start_date: date = Field(examples=["2026-08-03"])
    # Incluso: "dal 3 al 5" sono tre giorni. Puo' coincidere con start_date.
    end_date: date = Field(examples=["2026-08-10"])
    note: str | None = Field(default=None, max_length=200, examples=["portiamo il cane"])
    # Solo se il chiamante o uno dei partecipanti e' proprietario (403 altrimenti).
    is_priority: bool = False
    # Chi c'e': almeno una persona, chiunque sia attivo (anche Sofia e Giorgia).
    participant_ids: list[int] = Field(min_length=1, examples=[[4, 5]])

    _note = field_validator("note")(_strip)


class BookingUpdate(BaseModel):
    house_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    # null = invariata; "" = toglie la nota.
    note: str | None = Field(default=None, max_length=200)
    is_priority: bool | None = None
    # Se presente sostituisce l'intera lista.
    participant_ids: list[int] | None = Field(default=None, min_length=1)

    _note = field_validator("note")(_strip)


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    house_id: int
    start_date: date
    end_date: date
    note: str | None
    is_priority: bool
    participant_ids: list[int]
    created_by_id: int
    created_at: datetime
    updated_at: datetime


class HouseProductCreate(BaseModel):
    name: str = Field(max_length=80, examples=["Carta igienica"])

    _name = field_validator("name")(_strip_nonempty)


class HouseProductUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    is_checked: bool | None = None

    _name = field_validator("name")(_strip_nonempty)


class HouseProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    house_id: int
    name: str
    is_checked: bool
    updated_by_id: int | None
    updated_at: datetime


# --- Notifiche push (Fase 4) -----------------------------------------------


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=128)
    auth: str = Field(max_length=64)


class PushSubscriptionIn(BaseModel):
    # E' esattamente subscription.toJSON() del browser: il frontend lo inoltra
    # com'e', senza rimaneggiarlo.
    endpoint: str = Field(max_length=2000, examples=["https://web.push.apple.com/..."])
    keys: PushKeys


class PushKeyOut(BaseModel):
    # La chiave pubblica VAPID, che nel browser diventa applicationServerKey.
    public_key: str


# --- Board -----------------------------------------------------------------

PersonStatus = Literal["free", "available", "busy"]


class BoardPerson(BaseModel):
    person: PersonOut
    # free      = nessuna voce in corso
    # available = voce in corso ma dichiarata "disponibile comunque"
    # busy      = voce in corso
    status: PersonStatus
    current: EntryOut | None
    upcoming: list[EntryOut]


class BoardOut(BaseModel):
    now: datetime
    people: list[BoardPerson]
    open_tasks: list[TaskOut]
