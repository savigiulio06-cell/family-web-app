"""Prenotazioni delle case: CRUD, permessi, priorita' e segnalazioni.

Le date sono giorni ("2026-10-03"), non istanti: e' il secondo punto
dell'API che non parla UTC, dopo gli orari del programma fisso. Le
sovrapposizioni non bloccano mai: qui si verifica solo *chi viene avvisato*,
con l'invio finto di conftest.py, mai la rete. Vedi docs/case.md.
"""

from datetime import date

import pytest
from sqlalchemy import func, select

from app.bookings import names_text, period_text
from app.models import Person, booking_participants
from tests.conftest import as_person


@pytest.fixture
def sofia(db, people) -> Person:
    """Persona gestita dalla mamma, senza account, come Sofia in produzione."""
    person = Person(name="Sofia", color="#0891B2", managed_by_id=people["Mamma"].id)
    db.add(person)
    db.commit()
    return person


@pytest.fixture
def book(client, people, houses):
    """Crea una prenotazione: book(participants=("Luca", "Mamma"), start="2026-10-03")."""

    def make(
        headers=None,
        house="Casa al mare",
        start="2026-10-03",
        end="2026-10-10",
        participants=("Luca",),
        **fields,
    ):
        payload = {
            "house_id": houses[house].id,
            "start_date": start,
            "end_date": end,
            "participant_ids": [people[name].id for name in participants],
        }
        payload.update(fields)
        r = client.post("/api/bookings", json=payload, headers=headers)
        assert r.status_code == 201, r.text
        return r.json()

    return make


def _ids(people, *names):
    return [people[n].id for n in names]


# --- CRUD ------------------------------------------------------------------


def test_creazione_minima(client, people, houses, book):
    booking = book(note="  portiamo il cane ")
    assert booking["house_id"] == houses["Casa al mare"].id
    assert booking["start_date"] == "2026-10-03"
    assert booking["end_date"] == "2026-10-10"
    assert booking["note"] == "portiamo il cane"
    assert booking["is_priority"] is False
    assert booking["participant_ids"] == _ids(people, "Luca")
    assert booking["created_by_id"] == people["Luca"].id


def test_un_giorno_solo_e_nota_vuota(book):
    booking = book(start="2026-10-03", end="2026-10-03", note="   ")
    assert booking["start_date"] == booking["end_date"] == "2026-10-03"
    assert booking["note"] is None


def test_validazioni_in_creazione(client, people, houses):
    base = {
        "house_id": houses["Casa al mare"].id,
        "start_date": "2026-10-10",
        "end_date": "2026-10-03",
        "participant_ids": _ids(people, "Luca"),
    }
    # ultimo giorno prima del primo
    assert client.post("/api/bookings", json=base).status_code == 422
    ok = {**base, "end_date": "2026-10-12"}
    # casa inesistente
    assert client.post("/api/bookings", json={**ok, "house_id": 9999}).status_code == 404
    # nessun partecipante
    assert client.post("/api/bookings", json={**ok, "participant_ids": []}).status_code == 422
    # nota troppo lunga
    assert client.post("/api/bookings", json={**ok, "note": "a" * 201}).status_code == 422
    # una data e' un giorno, non un istante
    r = client.post("/api/bookings", json={**ok, "start_date": "2026-10-03T10:00:00Z"})
    assert r.status_code == 422
    assert client.get("/api/bookings").json() == []


def test_partecipanti_senza_doppioni_in_ordine_di_id(client, people, book):
    booking = book(participant_ids=_ids(people, "Nonna", "Luca", "Nonna", "Mamma"))
    assert booking["participant_ids"] == _ids(people, "Luca", "Mamma", "Nonna")


def test_non_esclusiva_piu_prenotazioni_stessi_giorni(client, people, book):
    # Nessun 409: la stessa casa negli stessi giorni, da persone diverse.
    first = book(participants=("Luca",))
    second = book(headers=as_person(people["Mamma"]), participants=("Mamma",))
    third = book(participants=("Luca", "Nonna"))  # persino la stessa persona due volte
    ids = [b["id"] for b in client.get("/api/bookings").json()]
    assert ids == [first["id"], second["id"], third["id"]]


def test_lista_finestra_e_filtro_per_casa(client, houses, book):
    # NOW e' il 10 settembre 2026: la finestra di default va da oggi a un anno.
    book(start="2026-08-20", end="2026-08-30")  # finita
    ongoing = book(start="2026-09-05", end="2026-09-12")  # in corso oggi
    today = book(start="2026-09-10", end="2026-09-10")  # solo oggi
    next_year = book(start="2027-09-01", end="2027-09-10")  # dentro l'anno
    book(start="2027-09-20", end="2027-09-25")  # oltre
    other = book(house="Casa in montagna", start="2026-12-24", end="2027-01-02")

    ids = [b["id"] for b in client.get("/api/bookings").json()]
    assert ids == [ongoing["id"], today["id"], other["id"], next_year["id"]]

    # Finestra esplicita: entrambi gli estremi inclusi, basta toccarla.
    r = client.get("/api/bookings", params={"from": "2026-08-30", "to": "2026-09-05"})
    assert [b["start_date"] for b in r.json()] == ["2026-08-20", "2026-09-05"]

    r = client.get("/api/bookings", params={"house_id": houses["Casa in montagna"].id})
    assert [b["id"] for b in r.json()] == [other["id"]]
    assert client.get("/api/bookings", params={"house_id": 9999}).json() == []


def test_modifica(client, people, houses, book):
    booking_id = book(note="col cane")["id"]

    r = client.patch(f"/api/bookings/{booking_id}", json={"end_date": "2026-10-12"})
    assert r.status_code == 200
    assert r.json()["end_date"] == "2026-10-12"
    assert r.json()["note"] == "col cane"  # invariata

    r = client.patch(
        f"/api/bookings/{booking_id}",
        json={"house_id": houses["Casa in montagna"].id, "participant_ids": _ids(people, "Mamma", "Luca")},
    )
    assert r.json()["house_id"] == houses["Casa in montagna"].id
    assert r.json()["participant_ids"] == _ids(people, "Luca", "Mamma")

    # "" toglie la nota
    r = client.patch(f"/api/bookings/{booking_id}", json={"note": ""})
    assert r.json()["note"] is None

    # date incoerenti dopo la modifica
    r = client.patch(f"/api/bookings/{booking_id}", json={"start_date": "2026-10-20"})
    assert r.status_code == 422
    # casa inesistente, lista partecipanti vuota, prenotazione inesistente
    assert client.patch(f"/api/bookings/{booking_id}", json={"house_id": 9999}).status_code == 404
    assert client.patch(f"/api/bookings/{booking_id}", json={"participant_ids": []}).status_code == 422
    assert client.patch("/api/bookings/9999", json={"note": "x"}).status_code == 404


def test_modifica_e_cancellazione_solo_di_chi_ha_inserito(client, people, book):
    # Inserita da Luca, ma ci va la mamma: conta chi l'ha inserita.
    booking_id = book(participants=("Mamma",))["id"]
    mamma = as_person(people["Mamma"])
    r = client.patch(f"/api/bookings/{booking_id}", json={"note": "x"}, headers=mamma)
    assert r.status_code == 403
    assert client.delete(f"/api/bookings/{booking_id}", headers=mamma).status_code == 403
    assert client.patch(f"/api/bookings/{booking_id}", json={"note": "x"}).status_code == 200


def test_cancellazione_porta_via_anche_i_partecipanti(client, db, people, book):
    booking_id = book(participants=("Luca", "Mamma"))["id"]
    assert db.scalar(select(func.count()).select_from(booking_participants)) == 2

    assert client.delete(f"/api/bookings/{booking_id}").status_code == 204
    assert client.delete(f"/api/bookings/{booking_id}").status_code == 404
    assert client.get("/api/bookings").json() == []
    assert db.scalar(select(func.count()).select_from(booking_participants)) == 0


# --- Chi si puo' aggiungere ------------------------------------------------


def test_chiunque_aggiunge_chiunque_sia_attivo(client, people, book):
    booking = book(participants=("Mamma", "Nonna"))  # Luca, senza esserci lui
    assert booking["participant_ids"] == _ids(people, "Mamma", "Nonna")
    assert booking["created_by_id"] == people["Luca"].id


def test_persona_gestita_la_aggiunge_chiunque(client, db, people, houses, sofia, book):
    # Eccezione delle sole prenotazioni: Luca non gestisce Sofia, ma la porta
    # al mare. Le voci e il programma fisso di Sofia restano della mamma.
    booking = book(participant_ids=[people["Luca"].id, sofia.id])
    assert booking["participant_ids"] == [people["Luca"].id, sofia.id]
    assert booking["created_by_id"] == people["Luca"].id
    # la mamma, come prima
    booking = book(
        headers=as_person(people["Mamma"]), participant_ids=[people["Mamma"].id, sofia.id]
    )
    assert booking["participant_ids"] == [people["Mamma"].id, sofia.id]

    # anche in modifica
    mine = book()["id"]
    r = client.patch(
        f"/api/bookings/{mine}", json={"participant_ids": [people["Luca"].id, sofia.id]}
    )
    assert r.status_code == 200
    assert r.json()["participant_ids"] == [people["Luca"].id, sofia.id]

    # Il 403 resta solo per chi non e' attivo, gestito o no.
    sofia.is_active = False
    db.commit()
    payload = {
        "house_id": houses["Casa al mare"].id,
        "start_date": "2026-10-03",
        "end_date": "2026-10-10",
        "participant_ids": [people["Luca"].id, sofia.id],
    }
    assert client.post("/api/bookings", json=payload).status_code == 403


def test_voci_della_persona_gestita_restano_della_mamma(client, people, sofia):
    # L'eccezione delle prenotazioni non si allarga a voci e programma fisso.
    r = client.post("/api/entries", json={"label": "nuoto", "person_id": sofia.id})
    assert r.status_code == 403
    r = client.post(
        "/api/weekly-slots", json={"weekday": 0, "label": "nuoto", "person_id": sofia.id}
    )
    assert r.status_code == 403


def test_persona_inesistente_o_disattivata(client, db, people, houses):
    people["Nonna"].is_active = False
    db.commit()
    for person_id in (9999, people["Nonna"].id):
        r = client.post(
            "/api/bookings",
            json={
                "house_id": houses["Casa al mare"].id,
                "start_date": "2026-10-03",
                "end_date": "2026-10-10",
                "participant_ids": [person_id],
            },
        )
        assert r.status_code == 403  # non un 500 da foreign key


# --- Priorita' dei proprietari ---------------------------------------------


def test_priorita_solo_con_un_proprietario(client, people, houses, book):
    payload = {
        "house_id": houses["Casa al mare"].id,
        "start_date": "2026-10-03",
        "end_date": "2026-10-10",
        "is_priority": True,
        "participant_ids": _ids(people, "Luca"),
    }
    # Luca da solo: no
    assert client.post("/api/bookings", json=payload).status_code == 403
    # con la nonna tra i partecipanti: si'
    assert book(is_priority=True, participants=("Luca", "Nonna"))["is_priority"] is True
    # la nonna che prenota, anche per altri: si'
    nonna = as_person(people["Nonna"])
    assert book(headers=nonna, is_priority=True, participants=("Nonna",))["is_priority"] is True
    assert book(headers=nonna, is_priority=True, participants=("Luca",))["is_priority"] is True


def test_priorita_in_modifica(client, people, book):
    booking_id = book(participants=("Luca", "Nonna"))["id"]
    r = client.patch(f"/api/bookings/{booking_id}", json={"is_priority": True})
    assert r.status_code == 200
    assert r.json()["is_priority"] is True

    # Togliere la nonna da una prenotazione prioritaria di Luca: non resta
    # nessun proprietario, quindi no.
    r = client.patch(f"/api/bookings/{booking_id}", json={"participant_ids": _ids(people, "Luca")})
    assert r.status_code == 403
    # Prima si toglie la priorita', poi va bene.
    r = client.patch(
        f"/api/bookings/{booking_id}",
        json={"is_priority": False, "participant_ids": _ids(people, "Luca")},
    )
    assert r.status_code == 200


# --- Segnalazioni ----------------------------------------------------------


def test_prioritaria_avvisa_chi_ha_gia_prenotato(client, people, book, sender, subscribe):
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    subscribe("Nonna", "https://push.example.com/nonna")
    normal = book(participants=("Luca", "Mamma"))  # 3-10 ott
    assert sender.inviati == []  # nessuna prioritaria sopra: silenzio

    priority = book(
        headers=as_person(people["Nonna"]),
        start="2026-10-08",
        end="2026-10-12",
        participants=("Nonna",),
        is_priority=True,
    )
    # A Luca e alla mamma, non alla nonna: e' la sua azione.
    assert sorted(sender.endpoints) == sorted([luca, mamma])
    _, payload = sender.inviati[0]
    assert payload == {
        "title": "Prenotazione prioritaria a Casa al mare",
        "body": "Nonna dal 8 al 12 ott: si sovrappone alla tua prenotazione dal 3 al 10 ott.",
        "url": "/#case",
        "tag": f"booking-{priority['id']}-over-{normal['id']}",
    }
    # La prenotazione di Luca e' rimasta com'era: nessuno spostamento.
    listed = client.get("/api/bookings").json()
    assert [(b["id"], b["start_date"], b["end_date"]) for b in listed] == [
        (normal["id"], "2026-10-03", "2026-10-10"),
        (priority["id"], "2026-10-08", "2026-10-12"),
    ]


def test_prioritaria_avvisa_anche_chi_ha_inserito_senza_esserci(
    client, people, book, sender, subscribe
):
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    book(participants=("Mamma",))  # inserita da Luca per la mamma
    book(headers=as_person(people["Nonna"]), participants=("Nonna",), is_priority=True)
    assert sorted(sender.endpoints) == sorted([luca, mamma])


def test_prioritaria_non_avvisa_chi_non_e_toccato(client, people, book, sender, subscribe):
    subscribe("Luca")
    subscribe("Mamma")
    book(house="Casa in montagna")  # altra casa
    book(start="2026-10-11", end="2026-10-15")  # il giorno dopo la fine
    book(headers=as_person(people["Mamma"]), participants=("Mamma",))  # si tocca
    sender.inviati.clear()

    book(headers=as_person(people["Nonna"]), participants=("Nonna",), is_priority=True)
    assert len(sender.inviati) == 1  # solo la mamma
    sender.inviati.clear()

    # Due prioritarie sovrapposte tra loro non si avvisano a vicenda.
    book(
        headers=as_person(people["Nonna"]),
        start="2026-10-05",
        end="2026-10-06",
        participants=("Nonna",),
        is_priority=True,
    )
    assert len(sender.inviati) == 1  # di nuovo solo la mamma


def test_estremi_inclusi_si_toccano(client, people, book, sender, subscribe):
    subscribe("Luca")
    book(start="2026-10-03", end="2026-10-05")
    book(
        headers=as_person(people["Nonna"]),
        start="2026-10-05",
        end="2026-10-08",
        participants=("Nonna",),
        is_priority=True,
    )
    assert len(sender.inviati) == 1
    _, payload = sender.inviati[0]
    assert payload["body"] == "Nonna dal 5 al 8 ott: si sovrappone alla tua prenotazione dal 3 al 5 ott."


def test_chi_mette_la_priorita_non_avvisa_se_stesso(client, people, book, sender, subscribe):
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    subscribe("Nonna")
    nonna = as_person(people["Nonna"])
    book(headers=nonna, participants=("Nonna",))  # la nonna, normale
    book(headers=nonna, participants=("Nonna",), is_priority=True)
    assert sender.inviati == []  # nessun altro in quella prenotazione

    book(headers=nonna, participants=("Nonna", "Mamma"))
    sender.inviati.clear()
    book(headers=nonna, participants=("Nonna",), is_priority=True, start="2026-10-09", end="2026-10-09")
    # Delle due normali sovrapposte, solo la mamma ha qualcosa da sapere.
    assert sender.endpoints == [mamma]


def test_prenotazione_normale_sopra_una_prioritaria_avvisa_chi_prenota(
    client, people, book, sender, subscribe
):
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    subscribe("Nonna")
    priority = book(headers=as_person(people["Nonna"]), participants=("Nonna",), is_priority=True)
    assert sender.inviati == []

    normal = book(start="2026-10-08", end="2026-10-12", participants=("Luca", "Mamma"))
    # A chi ha prenotato (Luca, compreso) e a chi ci va (la mamma); non alla nonna.
    assert sorted(sender.endpoints) == sorted([luca, mamma])
    _, payload = sender.inviati[0]
    assert payload == {
        "title": "Attenzione: prenotazione prioritaria a Casa al mare",
        "body": (
            "C'e' gia' una prenotazione prioritaria di Nonna dal 3 al 10 ott, "
            "sovrapposta alla tua dal 8 al 12 ott."
        ),
        "url": "/#case",
        "tag": f"booking-{normal['id']}-under-{priority['id']}",
    }
    # Nessun blocco: la prenotazione c'e'.
    assert len(client.get("/api/bookings").json()) == 2


def test_modifica_riavvisa_solo_se_cambia_cio_che_conta(
    client, people, houses, book, sender, subscribe
):
    subscribe("Luca")
    book(headers=as_person(people["Nonna"]), participants=("Nonna",), is_priority=True)
    normal_id = book()["id"]
    assert len(sender.inviati) == 1
    sender.inviati.clear()

    # Nota e partecipanti: nessuno viene svegliato.
    client.patch(f"/api/bookings/{normal_id}", json={"note": "col cane"})
    client.patch(
        f"/api/bookings/{normal_id}", json={"participant_ids": _ids(people, "Luca", "Mamma")}
    )
    assert sender.inviati == []

    # Giorni, ancora sovrapposti: si riavvisa, con lo stesso tag (sostituisce).
    r = client.patch(f"/api/bookings/{normal_id}", json={"end_date": "2026-10-15"})
    assert r.status_code == 200
    assert len(sender.inviati) == 1
    assert sender.inviati[0][1]["tag"].startswith(f"booking-{normal_id}-under-")
    assert "sovrapposta alla tua dal 3 al 15 ott" in sender.inviati[0][1]["body"]
    sender.inviati.clear()

    # Spostata via dalla prioritaria: niente da segnalare.
    client.patch(
        f"/api/bookings/{normal_id}", json={"start_date": "2026-10-20", "end_date": "2026-10-25"}
    )
    assert sender.inviati == []
    # Cambio casa, dove non c'e' nessuno: niente.
    client.patch(f"/api/bookings/{normal_id}", json={"house_id": houses["Casa in montagna"].id})
    assert sender.inviati == []


def test_prioritaria_spostata_sopra_una_normale_avvisa(client, people, book, sender, subscribe):
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    book()  # Luca, 3-10 ott
    nonna = as_person(people["Nonna"])
    priority_id = book(
        headers=nonna,
        start="2026-10-20",
        end="2026-10-25",
        participants=("Nonna",),
        is_priority=True,
    )["id"]
    assert sender.inviati == []

    r = client.patch(
        f"/api/bookings/{priority_id}",
        json={"start_date": "2026-10-09", "end_date": "2026-10-12"},
        headers=nonna,
    )
    assert r.status_code == 200
    assert sender.endpoints == [luca]

    # Alzare la priorita' su una prenotazione normale gia' sovrapposta: idem.
    plain_id = book(headers=nonna, participants=("Nonna",))["id"]
    sender.inviati.clear()
    client.patch(f"/api/bookings/{plain_id}", json={"is_priority": True}, headers=nonna)
    assert sender.endpoints == [luca]


def test_cancellazione_non_avvisa(client, people, book, sender, subscribe):
    subscribe("Luca")
    book()
    nonna = as_person(people["Nonna"])
    priority_id = book(headers=nonna, participants=("Nonna",), is_priority=True)["id"]
    sender.inviati.clear()
    assert client.delete(f"/api/bookings/{priority_id}", headers=nonna).status_code == 204
    assert sender.inviati == []


def test_senza_telefoni_iscritti_non_si_rompe_niente(client, people, book, sender):
    book()
    book(headers=as_person(people["Nonna"]), participants=("Nonna",), is_priority=True)
    assert sender.inviati == []


# --- I testi ---------------------------------------------------------------


def test_testi_dei_periodi_e_dei_nomi(people):
    assert period_text(date(2026, 10, 3), date(2026, 10, 3)) == "il 3 ott"
    assert period_text(date(2026, 10, 3), date(2026, 10, 10)) == "dal 3 al 10 ott"
    assert period_text(date(2026, 7, 28), date(2026, 8, 3)) == "dal 28 lug al 3 ago"
    assert period_text(date(2026, 12, 28), date(2027, 1, 3)) == "dal 28 dic al 3 gen"

    assert names_text([]) == ""
    assert names_text([people["Nonna"]]) == "Nonna"
    assert names_text([people["Luca"], people["Nonna"]]) == "Luca e Nonna"
    assert names_text([people["Luca"], people["Mamma"], people["Nonna"]]) == "Luca, Mamma e Nonna"
