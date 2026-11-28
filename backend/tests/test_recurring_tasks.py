"""Compiti ricorrenti: il router (fiducia familiare) e la generazione del compito del giorno.

La generazione si prova come i promemoria in test_reminders.py: orologio
finto, invio finto, nessuna rete. NOW (conftest.py) e' giovedi' 10 settembre
2026, 10:00 UTC, cioe' le 12:00 a Roma: `weekday` 3.
"""

from datetime import date, datetime, time

from sqlalchemy import select

from app.models import RecurringTask, Task
from app.reminders import generate_recurring_tasks, run_due_reminders
from tests.conftest import as_person, iso

GIOVEDI = 3


def modello(
    db,
    people,
    *,
    weekday: int = GIOVEDI,
    due_time: time = time(20, 0),
    remind_time: time | None = None,
    title: str = "Andare a prendere le sorelle",
    creato_da: str = "Mamma",
) -> RecurringTask:
    template = RecurringTask(
        weekday=weekday,
        title=title,
        due_time=due_time,
        remind_time=remind_time,
        created_by_id=people[creato_da].id,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


def compiti(db) -> list[Task]:
    db.expire_all()
    return list(db.scalars(select(Task).order_by(Task.id)))


def utc(value: str) -> datetime:
    return datetime.fromisoformat(value)


# --- Router ----------------------------------------------------------------


def test_creazione(client, people, sender, subscribe):
    subscribe("Nonna")
    r = client.post(
        "/api/recurring-tasks",
        json={
            "weekday": 0,
            "title": "  Portare Sofia a scuola ",
            "due_time": "08:30",
            "remind_time": "08:00",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["weekday"] == 0
    assert body["title"] == "Portare Sofia a scuola"
    # Ore locali, come sono state scritte: nessuna conversione UTC.
    assert body["due_time"] == "08:30:00"
    assert body["remind_time"] == "08:00:00"
    assert body["last_generated_on"] is None
    assert body["created_by_id"] == people["Luca"].id
    # Creare il modello non crea il compito e non avvisa nessuno: lo fa la generazione.
    assert client.get("/api/tasks").json() == []
    assert sender.inviati == []


def test_validazioni(client):
    for payload in (
        {"weekday": 7, "title": "x", "due_time": "08:00"},
        {"weekday": -1, "title": "x", "due_time": "08:00"},
        {"weekday": 0, "title": "   ", "due_time": "08:00"},
        {"weekday": 0, "title": "x"},
    ):
        assert client.post("/api/recurring-tasks", json=payload).status_code == 422, payload

    r = client.post(
        "/api/recurring-tasks",
        json={"weekday": 0, "title": "x", "due_time": "08:00", "remind_time": "08:30"},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Il promemoria deve precedere la scadenza."


def test_lista_in_ordine_di_giorno_e_ora(client):
    for weekday, due_time in ((4, "08:00"), (0, "18:00"), (0, "07:30")):
        client.post(
            "/api/recurring-tasks",
            json={"weekday": weekday, "title": "x", "due_time": due_time},
        )
    elenco = client.get("/api/recurring-tasks").json()
    assert [(t["weekday"], t["due_time"]) for t in elenco] == [
        (0, "07:30:00"),
        (0, "18:00:00"),
        (4, "08:00:00"),
    ]


def test_chiunque_crea_e_cancella(client, people):
    """Fiducia familiare, come sui compiti: nessun controllo su chi l'ha inserito."""
    r = client.post(
        "/api/recurring-tasks",
        json={"weekday": 0, "title": "Spesa", "due_time": "18:00"},
        headers=as_person(people["Mamma"]),
    )
    assert r.status_code == 201
    template_id = r.json()["id"]

    # Lo cancella Luca, che non l'ha creato.
    assert client.delete(f"/api/recurring-tasks/{template_id}").status_code == 204
    assert client.get("/api/recurring-tasks").json() == []
    assert client.delete(f"/api/recurring-tasks/{template_id}").status_code == 404


def test_cancellare_il_modello_lascia_i_compiti_generati(client, db, people, clock, sender):
    template = modello(db, people)
    assert generate_recurring_tasks(db, clock.now, sender) == 1

    assert client.delete(f"/api/recurring-tasks/{template.id}").status_code == 204

    (task,) = compiti(db)
    assert task.title == "Andare a prendere le sorelle"
    assert task.recurring_task_id is None
    # Resta un compito normale, che si prende e si cancella come gli altri.
    assert client.post(f"/api/tasks/{task.id}/claim").status_code == 200
    assert client.delete(f"/api/tasks/{task.id}").status_code == 204


def test_un_compito_creato_a_mano_non_ha_modello(client):
    r = client.post("/api/tasks", json={"title": "x", "due_at": "2026-09-10T18:00:00Z"})
    assert r.json()["recurring_task_id"] is None


# --- Generazione -----------------------------------------------------------


def test_il_giorno_giusto_genera_il_compito(db, people, clock, sender):
    template = modello(db, people, due_time=time(20, 0), remind_time=time(19, 30))

    assert generate_recurring_tasks(db, clock.now, sender) == 1

    (task,) = compiti(db)
    assert task.title == "Andare a prendere le sorelle"
    # Ore di casa convertite in UTC: in settembre Roma e' a +2.
    assert task.due_at == utc("2026-09-10T18:00:00+00:00")
    assert task.remind_at == utc("2026-09-10T17:30:00+00:00")
    assert task.recurring_task_id == template.id
    assert task.created_by_id == people["Mamma"].id
    assert task.claimed_by_id is None and task.done_at is None
    db.refresh(template)
    assert template.last_generated_on == date(2026, 9, 10)


def test_due_giri_nello_stesso_giorno_non_duplicano(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    modello(db, people)

    assert generate_recurring_tasks(db, clock.now, sender) == 1
    clock.advance(seconds=30)
    assert generate_recurring_tasks(db, clock.now, sender) == 0
    clock.advance(hours=5)
    assert generate_recurring_tasks(db, clock.now, sender) == 0

    assert len(compiti(db)) == 1
    assert len(sender.inviati) == 1


def test_un_giorno_sbagliato_non_genera(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    template = modello(db, people, weekday=GIOVEDI + 1)

    assert generate_recurring_tasks(db, clock.now, sender) == 0
    assert compiti(db) == []
    assert sender.inviati == []
    db.refresh(template)
    assert template.last_generated_on is None


def test_la_notifica_e_quella_di_un_compito_nuovo_una_volta_sola(
    db, people, clock, sender, subscribe
):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    modello(db, people, due_time=time(20, 0))

    generate_recurring_tasks(db, clock.now, sender)
    generate_recurring_tasks(db, clock.now, sender)

    (task,) = compiti(db)
    assert sorted(sender.endpoints) == sorted([nonna, luca])
    for _, payload in sender.inviati:
        assert payload == {
            "title": "Nuovo compito",
            "body": "Andare a prendere le sorelle — entro le 20:00",
            "url": "/",
            "tag": f"task-{task.id}-new",
        }


def test_nessuna_notifica_in_piu_prima_del_promemoria(db, people, clock, sender, subscribe):
    """Il promemoria del compito generato resta quello di sempre: alla sua ora."""
    subscribe("Nonna")
    modello(db, people, due_time=time(20, 0), remind_time=time(19, 30))

    generate_recurring_tasks(db, clock.now, sender)
    assert run_due_reminders(db, clock.now, sender) == 0
    assert len(sender.inviati) == 1

    clock.advance(hours=7, minutes=31)  # 19:31 a Roma
    assert generate_recurring_tasks(db, clock.now, sender) == 0
    assert run_due_reminders(db, clock.now, sender) == 1
    assert len(sender.inviati) == 2


def test_ora_gia_passata_non_genera_e_riprova_la_settimana_dopo(
    db, people, clock, sender, subscribe
):
    """Come per i promemoria: meglio nessun compito che uno gia' scaduto."""
    subscribe("Nonna")
    template = modello(db, people, due_time=time(11, 0))  # sono le 12:00 a Roma

    assert generate_recurring_tasks(db, clock.now, sender) == 0
    assert compiti(db) == []
    assert sender.inviati == []
    # Marcato lo stesso: non si riconsidera a ogni giro.
    db.refresh(template)
    assert template.last_generated_on == date(2026, 9, 10)

    clock.advance(days=7, hours=-4)  # giovedi' dopo, 08:00 a Roma
    assert generate_recurring_tasks(db, clock.now, sender) == 1
    assert compiti(db)[0].due_at == utc("2026-09-17T09:00:00+00:00")


def test_non_compare_a_mezzanotte(db, people, clock, sender, subscribe):
    """La notifica "Nuovo compito" sveglierebbe tutti: si aspettano le 7."""
    subscribe("Nonna")
    template = modello(db, people, due_time=time(20, 0))

    clock.now = utc("2026-09-09T22:30:00+00:00")  # giovedi' 00:30 a Roma
    assert generate_recurring_tasks(db, clock.now, sender) == 0
    clock.now = utc("2026-09-10T04:59:00+00:00")  # 06:59
    assert generate_recurring_tasks(db, clock.now, sender) == 0
    db.refresh(template)
    assert template.last_generated_on is None

    clock.now = utc("2026-09-10T05:00:00+00:00")  # 07:00
    assert generate_recurring_tasks(db, clock.now, sender) == 1
    assert len(sender.inviati) == 1


def test_un_compito_prima_delle_7_compare_da_mezzanotte(db, people, clock, sender):
    """Aspettando le 7 sarebbe gia' scaduto, e non comparirebbe mai."""
    modello(db, people, due_time=time(6, 45))

    clock.now = utc("2026-09-09T21:59:00+00:00")  # mercoledi' 23:59 a Roma
    assert generate_recurring_tasks(db, clock.now, sender) == 0
    clock.now = utc("2026-09-09T22:00:00+00:00")  # giovedi' 00:00
    assert generate_recurring_tasks(db, clock.now, sender) == 1
    assert compiti(db)[0].due_at == utc("2026-09-10T04:45:00+00:00")


def test_conta_il_giorno_di_casa_non_quello_utc(db, people, clock, sender):
    """Alle 01:05 di giovedi' a Roma in UTC e' ancora mercoledi'."""
    modello(db, people, weekday=GIOVEDI, due_time=time(1, 30))

    clock.now = utc("2026-09-09T23:05:00+00:00")
    assert generate_recurring_tasks(db, clock.now, sender) == 1
    assert compiti(db)[0].due_at == utc("2026-09-09T23:30:00+00:00")


def test_con_l_ora_solare_l_orario_non_slitta(db, people, clock, sender):
    """Le 8:30 restano le 8:30 di casa anche dopo il cambio d'ora (Roma a +1)."""
    modello(db, people, due_time=time(8, 30))

    clock.now = utc("2026-11-05T07:00:00+00:00")  # giovedi', 08:00 a Roma
    assert generate_recurring_tasks(db, clock.now, sender) == 1
    assert iso(compiti(db)[0].due_at) == "2026-11-05T07:30:00Z"
