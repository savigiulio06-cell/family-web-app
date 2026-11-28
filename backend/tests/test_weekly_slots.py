"""Programma fisso settimanale: CRUD e permessi, ricalcando test_entries.py.

Gli orari sono `time` locali ("18:00"), senza fuso: e' l'unico punto
dell'API che non parla UTC, e i test lo fissano.
"""

import pytest

from app.models import Person
from tests.conftest import as_person


@pytest.fixture
def sofia(db, people) -> Person:
    """Persona gestita dalla mamma, senza account, come Sofia in produzione."""
    person = Person(name="Sofia", color="#0891B2", managed_by_id=people["Mamma"].id)
    db.add(person)
    db.commit()
    return person


def _slot(client, headers=None, **fields):
    payload = {"weekday": 0, "label": "nuoto", "start_time": "18:00", "end_time": "19:00"}
    payload.update(fields)
    r = client.post("/api/weekly-slots", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# --- CRUD ------------------------------------------------------------------


def test_creazione_minima(client, people):
    slot = _slot(client, label="  nuoto ", location="  piscina comunale ")
    assert slot["person_id"] == people["Luca"].id
    assert slot["created_by_id"] == people["Luca"].id
    assert slot["weekday"] == 0
    assert slot["label"] == "nuoto"
    assert slot["location"] == "piscina comunale"
    # Orari locali, come sono stati scritti: nessuna conversione UTC.
    assert slot["start_time"] == "18:00:00"
    assert slot["end_time"] == "19:00:00"


def test_slot_senza_orari(client):
    slot = _slot(client, weekday=5, label="dai nonni", start_time=None, end_time=None)
    assert slot["start_time"] is None
    assert slot["end_time"] is None
    assert slot["location"] is None


def test_validazioni_in_creazione(client):
    r = client.post("/api/weekly-slots", json={"weekday": 7, "label": "x"})
    assert r.status_code == 422
    r = client.post("/api/weekly-slots", json={"weekday": -1, "label": "x"})
    assert r.status_code == 422
    r = client.post("/api/weekly-slots", json={"weekday": 0, "label": "   "})
    assert r.status_code == 422
    r = client.post(
        "/api/weekly-slots",
        json={"weekday": 0, "label": "x", "start_time": "19:00", "end_time": "18:00"},
    )
    assert r.status_code == 422
    r = client.post("/api/weekly-slots", json={"weekday": 0, "label": "x", "start_time": "25:00"})
    assert r.status_code == 422
    assert client.get("/api/weekly-slots").json() == []


def test_lista_ordinata_e_filtrata_per_persona(client, people):
    _slot(client, weekday=2, label="mercoledi'")
    _slot(client, weekday=0, label="lunedi' tardi", start_time="20:00", end_time="21:00")
    _slot(client, weekday=0, label="lunedi' presto", start_time="08:00", end_time="09:00")
    _slot(client, weekday=0, label="della nonna", headers=as_person(people["Nonna"]))

    # Per giorno, poi per ora di inizio (la nonna e' alle 18, default di _slot).
    tutti = client.get("/api/weekly-slots").json()
    assert [s["label"] for s in tutti] == [
        "lunedi' presto",
        "della nonna",
        "lunedi' tardi",
        "mercoledi'",
    ]

    r = client.get("/api/weekly-slots", params={"person_id": people["Nonna"].id})
    assert [s["label"] for s in r.json()] == ["della nonna"]


def test_modifica(client):
    slot_id = _slot(client, location="piscina")["id"]

    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"label": "acquagym", "weekday": 3})
    assert r.status_code == 200
    assert r.json()["label"] == "acquagym"
    assert r.json()["weekday"] == 3
    assert r.json()["location"] == "piscina"  # invariato
    assert r.json()["start_time"] == "18:00:00"

    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"end_time": "20:00"})
    assert r.json()["end_time"] == "20:00:00"

    # fine prima dell'inizio, anche in modifica parziale
    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"end_time": "17:00"})
    assert r.status_code == 422

    # "" toglie il luogo; clear_times toglie gli orari
    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"location": "", "clear_times": True})
    assert r.json()["location"] is None
    assert r.json()["start_time"] is None
    assert r.json()["end_time"] is None


def test_cancellazione(client):
    slot_id = _slot(client)["id"]
    assert client.delete(f"/api/weekly-slots/{slot_id}").status_code == 204
    assert client.delete(f"/api/weekly-slots/{slot_id}").status_code == 404
    assert client.patch(f"/api/weekly-slots/{slot_id}", json={"label": "y"}).status_code == 404


# --- Permessi: stessi delle voci (app/permissions.py) ----------------------


def test_modifica_vietata_su_slot_altrui(client, people):
    slot_id = _slot(client)["id"]
    mamma = as_person(people["Mamma"])

    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"label": "manomesso"}, headers=mamma)
    assert r.status_code == 403
    assert client.delete(f"/api/weekly-slots/{slot_id}", headers=mamma).status_code == 403


def test_creazione_per_conto_della_persona_gestita(client, people, sofia):
    mamma = as_person(people["Mamma"])
    slot = _slot(client, headers=mamma, person_id=sofia.id, label="danza")
    assert slot["person_id"] == sofia.id
    assert slot["created_by_id"] == people["Mamma"].id

    r = client.get("/api/weekly-slots", params={"person_id": sofia.id})
    assert [s["label"] for s in r.json()] == ["danza"]


def test_creazione_rifiutata_per_persona_non_gestita(client, people, sofia):
    # Luca non gestisce ne' la Nonna ne' Sofia
    for person_id in (people["Nonna"].id, sofia.id):
        r = client.post(
            "/api/weekly-slots", json={"weekday": 0, "label": "x", "person_id": person_id}
        )
        assert r.status_code == 403

    # la mamma gestisce Sofia, non la Nonna
    r = client.post(
        "/api/weekly-slots",
        json={"weekday": 0, "label": "x", "person_id": people["Nonna"].id},
        headers=as_person(people["Mamma"]),
    )
    assert r.status_code == 403

    # persona inesistente: stesso 403, non un 500 da foreign key
    r = client.post("/api/weekly-slots", json={"weekday": 0, "label": "x", "person_id": 9999})
    assert r.status_code == 403

    assert client.get("/api/weekly-slots").json() == []


def test_la_persona_gestita_non_inserisce_nemmeno_per_se(client, people, sofia):
    r = client.post("/api/weekly-slots", json={"weekday": 0, "label": "x"}, headers=as_person(sofia))
    assert r.status_code == 403
    r = client.post(
        "/api/weekly-slots",
        json={"weekday": 0, "label": "x", "person_id": sofia.id},
        headers=as_person(sofia),
    )
    assert r.status_code == 403
    assert client.get("/api/weekly-slots").json() == []


def test_modifica_e_cancellazione_solo_di_chi_ha_creato(client, people, sofia):
    mamma = as_person(people["Mamma"])
    slot_id = _slot(client, headers=mamma, person_id=sofia.id, label="danza")["id"]

    # lo slot e' di Sofia, ma l'ha inserito la mamma: ne' Sofia ne' altri lo toccano
    for other in (sofia, people["Luca"]):
        r = client.patch(
            f"/api/weekly-slots/{slot_id}", json={"label": "manomesso"}, headers=as_person(other)
        )
        assert r.status_code == 403
        assert client.delete(f"/api/weekly-slots/{slot_id}", headers=as_person(other)).status_code == 403

    r = client.patch(f"/api/weekly-slots/{slot_id}", json={"label": "ginnastica"}, headers=mamma)
    assert r.status_code == 200
    assert r.json()["label"] == "ginnastica"
    assert client.delete(f"/api/weekly-slots/{slot_id}", headers=mamma).status_code == 204
