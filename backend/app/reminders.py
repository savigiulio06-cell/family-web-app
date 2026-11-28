"""Promemoria dei compiti: chi avvisare, quando non avvisare nessuno.

Nessun orologio e nessuna rete qui dentro: l'istante arriva da fuori e
l'invio e' un `Sender` passato dal chiamante. Cosi' i test verificano tutte le
condizioni con l'orologio finto di conftest.py e senza mai uscire in rete; il
giro vero lo fa app/scheduler.py. Disegno completo in docs/notifiche.md.

`broadcast` e' usato anche dal router dei compiti (creazione, claim, fatto):
qui sta il *come* si manda a un insieme di telefoni, li' il *quando*.

Qui sta anche la generazione dei compiti ricorrenti (`generate_recurring_tasks`),
per la stessa ragione: decide cosa fare a un certo istante, e il giro vero lo
fa lo scheduler.
"""

import logging
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models import Device, Person, PushSubscription, RecurringTask, Task
from app.push import PushFailed, PushGone, Sender

log = logging.getLogger(__name__)

# Il testo di una notifica arriva sul telefono senza passare da nessun
# frontend, quindi l'ora va scritta qui gia' leggibile. E' l'unica eccezione
# alla regola "il backend parla UTC, converte il client".
FAMILY_TZ = ZoneInfo("Europe/Rome")

# Il compito ricorrente del giorno non compare a mezzanotte: la sua notifica
# "Nuovo compito" sveglierebbe tutti i telefoni. Compare da quest'ora; solo un
# compito che scade prima compare da mezzanotte, altrimenti non comparirebbe
# mai (alle 7 sarebbe gia' scaduto).
RECURRING_FROM = time(7, 0)


def local_time(instant: datetime) -> str:
    """L'ora di un istante UTC come la legge la famiglia ("20:00")."""
    return instant.astimezone(FAMILY_TZ).strftime("%H:%M")


def notification_for(task: Task) -> dict:
    """Il payload che il service worker mostrera'."""
    return {
        "title": task.title,
        "body": f"entro le {local_time(task.due_at)} - tocca per prenderlo in carico",
        "url": "/",
        # Stesso tag = le notifiche dello stesso compito si sostituiscono
        # invece di impilarsi sulla schermata di blocco.
        "tag": f"task-{task.id}",
    }


def new_task_notification(task: Task) -> dict:
    """La notifica "Nuovo compito": la stessa per un compito creato a mano e
    per uno generato da un modello ricorrente."""
    return {
        "title": "Nuovo compito",
        "body": f"{task.title} — entro le {local_time(task.due_at)}",
        "url": "/",
        # Diverso dal tag del promemoria (`task-<id>`): sono due eventi dello
        # stesso compito e non devono sostituirsi sulla schermata di blocco.
        "tag": f"task-{task.id}-new",
    }


def _reachable():
    """Sottoscrizioni raggiungibili: dispositivo non revocato, persona attiva."""
    return (
        select(PushSubscription)
        .join(Device, PushSubscription.device_id == Device.id)
        .join(Person, Device.person_id == Person.id)
        .where(Device.revoked_at.is_(None), Person.is_active.is_(True))
        .order_by(PushSubscription.id)
    )


def active_subscriptions(db: Session) -> list[PushSubscription]:
    """Tutti i telefoni raggiungibili.

    Nessuna esclusione di chi ha creato il compito: chi scrive "chi prende le
    sorelle alle 20?" alle tre del pomeriggio vuole il promemoria anche per se'.
    """
    return list(db.scalars(_reachable()))


def subscriptions_for_person(db: Session, person_id: int) -> list[PushSubscription]:
    """Solo i telefoni raggiungibili di una persona (tutti, se ne ha due)."""
    return list(db.scalars(_reachable().where(Device.person_id == person_id)))


def broadcast(
    db: Session,
    payload: dict,
    send: Sender,
    now: datetime,
    subscriptions: list[PushSubscription] | None = None,
) -> int:
    """Manda il payload a `subscriptions` (default: tutti i telefoni attivi).

    Ritorna quanti l'hanno preso.
    """
    if subscriptions is None:
        subscriptions = active_subscriptions(db)
    sent = 0
    for subscription in subscriptions:
        try:
            send(subscription, payload)
        except PushGone as err:
            # Il browser ha buttato la sottoscrizione: ritentare non serve a
            # niente, la riga va via e il telefono si riattivera' dall'app.
            log.info("sottoscrizione %s rimossa: %s", subscription.id, err)
            db.delete(subscription)
            db.commit()
        except PushFailed as err:
            log.warning("notifica non consegnata (%s): %s", subscription.id, err)
        else:
            subscription.last_sent_at = now
            db.commit()
            sent += 1
    return sent


def run_due_reminders(db: Session, now: datetime, send: Sender) -> int:
    """Gestisce i promemoria scaduti. Ritorna quanti compiti ha trattato.

    "Trattato" non vuol dire "notificato a tutti": se la scadenza e' ormai
    passata non parte niente, e se il compito e' gia' preso in carico il
    promemoria arriva solo a chi se n'e' preso carico. In ogni caso il
    compito viene marcato perche' non torni a ogni giro.
    """
    due = db.scalars(
        select(Task)
        .where(
            Task.remind_at.is_not(None),
            Task.remind_at <= now,
            Task.reminded_at.is_(None),
            Task.done_at.is_(None),
        )
        .order_by(Task.remind_at, Task.id)
    ).all()

    handled = 0
    for task in due:
        # Letti prima della scrittura: dopo l'UPDATE decidono cosa fare.
        task_id, claimed_by_id, due_at = task.id, task.claimed_by_id, task.due_at
        payload = notification_for(task)

        # Stesso compare-and-set del riscatto della chiave (docs/accesso.md):
        # chi aggiorna la riga si prende il promemoria, chiunque altro lo
        # trova gia' preso. Vale anche se un domani il VPS girasse con piu'
        # worker, dove due processi vedrebbero lo stesso compito scaduto.
        taken = db.execute(
            update(Task)
            .where(Task.id == task_id, Task.reminded_at.is_(None))
            .values(reminded_at=now)
        )
        if taken.rowcount != 1:
            db.rollback()
            continue
        db.commit()
        handled += 1

        if due_at < now:
            # Il server e' stato fermo e il momento e' passato: una notifica
            # in ritardo e' peggio di nessuna notifica. Vale anche per chi
            # l'aveva preso in carico.
            log.info("promemoria %s non inviato: scadenza gia' passata", task_id)
            continue

        if claimed_by_id is not None:
            # La domanda "chi ci va?" ha gia' risposta: svegliare cinque
            # telefoni sarebbe solo rumore, e il rumore fa disattivare le
            # notifiche a tutti. Ma chi se n'e' preso carico il promemoria
            # lo vuole: e' lui che deve ricordarsi di andare.
            destinatari = broadcast(
                db, payload, send, now, subscriptions_for_person(db, claimed_by_id)
            )
            log.info(
                "promemoria %s inviato solo a chi lo ha preso in carico (%s telefoni)",
                task_id,
                destinatari,
            )
            continue

        destinatari = broadcast(db, payload, send, now)
        log.info("promemoria %s inviato a %s telefoni", task_id, destinatari)

    return handled


def _family_instant(day: date, at: time) -> datetime:
    """L'istante UTC di un'ora di casa in un certo giorno (ora legale compresa)."""
    return datetime.combine(day, at, tzinfo=FAMILY_TZ).astimezone(UTC)


def generate_recurring_tasks(db: Session, now: datetime, send: Sender) -> int:
    """Crea i compiti del giorno dai modelli ricorrenti. Ritorna quanti ne ha creati.

    Il giorno e' quello di casa (FAMILY_TZ), non quello UTC: fra mezzanotte e
    le due di notte in estate i due non coincidono. Ogni modello del giorno
    viene trattato una volta sola, grazie a `last_generated_on`:

    - prima di `RECURRING_FROM` non succede niente, e il modello si
      riconsidera al giro dopo; un compito che scade prima di quell'ora si
      genera invece da mezzanotte;
    - se l'ora del compito e' gia' passata (il server era fermo, o il modello
      e' stato creato a giornata inoltrata) non si genera niente, con lo
      stesso criterio di `run_due_reminders`: meglio nessun compito che uno
      gia' scaduto con la sua notifica. Il modello si marca lo stesso, e il
      compito tornera' la settimana dopo;
    - altrimenti nasce un `Task` normale, con la stessa notifica "Nuovo
      compito" di un compito creato a mano. Claim e promemoria poi seguono le
      strade di sempre, nessuna notifica in piu'.
    """
    local_now = now.astimezone(FAMILY_TZ)
    today = local_now.date()
    not_yet_today = or_(
        RecurringTask.last_generated_on.is_(None),
        RecurringTask.last_generated_on != today,
    )
    candidates = db.scalars(
        select(RecurringTask)
        .where(RecurringTask.weekday == today.weekday(), not_yet_today)
        .order_by(RecurringTask.due_time, RecurringTask.id)
    ).all()

    created = 0
    for template in candidates:
        if template.due_time >= RECURRING_FROM and local_now.time() < RECURRING_FROM:
            continue

        due_at = _family_instant(today, template.due_time)
        remind_at = (
            _family_instant(today, template.remind_time)
            if template.remind_time is not None
            else None
        )

        # Compare-and-set come per i promemoria: chi aggiorna la riga genera
        # il compito, chiunque altro lo trova gia' fatto.
        taken = db.execute(
            update(RecurringTask)
            .where(RecurringTask.id == template.id, not_yet_today)
            .values(last_generated_on=today)
        )
        if taken.rowcount != 1:
            db.rollback()
            continue

        if due_at < now:
            db.commit()
            log.info(
                "compito ricorrente %s non generato oggi: ora gia' passata", template.id
            )
            continue

        # Nella stessa transazione della marcatura: o entrambe o nessuna.
        task = Task(
            title=template.title,
            notes=template.notes,
            due_at=due_at,
            remind_at=remind_at,
            recurring_task_id=template.id,
            created_by_id=template.created_by_id,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        created += 1

        destinatari = broadcast(db, new_task_notification(task), send, now)
        log.info(
            "compito ricorrente %s generato (compito %s), avvisati %s telefoni",
            template.id,
            task.id,
            destinatari,
        )

    return created
