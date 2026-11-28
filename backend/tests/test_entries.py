import pytest

from app.models import Person
from tests.conftest import NOW, as_person, at, iso


@pytest.fixture
def sofia(db, people) -> Person:
    """Persona gestita dalla mamma, senza account, come Sofia in produzione."""
    person = Person(name="Sofia", color="#0891B2", managed_by_id=people["Mamma"].id)
    db.add(person)
    db.commit()
    return person


def test_voce_adesso_senza_orari(client, people):
    response = client.post("/api/entries", json={"label": "  palestra "})
    assert response.status_code == 201
    body = response.json()
    assert body["label"] == "palestra"
    assert body["location"] is None
    assert body["person_id"] == people["Luca"].id
    assert body["created_by_id"] == people["Luca"].id
    assert body["start_at"] == iso(NOW)
    assert body["end_at"] is None
    assert body["is_available"] is False


def test_voce_e_del_chiamante_se_non_indica_persona(client, people):
    response = client.post(
        "/api/entries",
        json={
            "label": "dal medico",
            "start_at": iso(at(days=1, hours=1)),
            "end_at": iso(at(days=1, hours=2)),
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["person_id"] == people["Luca"].id
    assert body["created_by_id"] == people["Luca"].id
    assert body["end_at"] == iso(at(days=1, hours=2))

    # person_id uguale al chiamante: permesso anche se nessuno lo gestisce
    response = client.post(
        "/api/entries", json={"person_id": people["Luca"].id, "label": "a casa"}
    )
    assert response.status_code == 201
    assert response.json()["person_id"] == people["Luca"].id

    # creata come un'altra persona (header diverso), risulta di quella persona
    response = client.post(
        "/api/entries",
        json={"label": "dal medico", "start_at": iso(at(days=1))},
        headers=as_person(people["Nonna"]),
    )
    assert response.status_code == 201
    assert response.json()["person_id"] == people["Nonna"].id


def test_validazioni_in_creazione(client):
    # datetime senza fuso orario: ambiguo, rifiutato
    r = client.post("/api/entries", json={"label": "x", "start_at": "2026-09-10T12:00:00"})
    assert r.status_code == 422
    # fine prima dell'inizio
    r = client.post(
        "/api/entries",
        json={"label": "x", "start_at": iso(at(hours=2)), "end_at": iso(at(hours=1))},
    )
    assert r.status_code == 422
    # testo vuoto
    r = client.post("/api/entries", json={"label": "   "})
    assert r.status_code == 422


def test_lista_finestra_di_default(client):
    def create(label, start, end=None):
        payload = {"label": label, "start_at": iso(start)}
        if end is not None:
            payload["end_at"] = iso(end)
        assert client.post("/api/entries", json=payload).status_code == 201

    create("finita un'ora fa", at(hours=-3), at(hours=-1))
    create("aperta da ieri", at(days=-1))
    create("in corso", at(hours=-1), at(hours=1))
    create("domani", at(days=1), at(days=1, hours=1))
    create("tra dieci giorni", at(days=10), at(days=10, hours=1))

    labels = [e["label"] for e in client.get("/api/entries").json()]
    assert labels == ["aperta da ieri", "in corso", "domani"]

    # finestra esplicita nel passato: la voce aperta da ieri la copre ancora
    r = client.get("/api/entries", params={"from": iso(at(hours=-4)), "to": iso(at(hours=-2))})
    assert [e["label"] for e in r.json()] == ["aperta da ieri", "finita un'ora fa"]


def test_lista_filtrata_per_persona(client, people):
    client.post("/api/entries", json={"label": "mia"})
    client.post("/api/entries", json={"label": "di mamma"}, headers=as_person(people["Mamma"]))
    r = client.get("/api/entries", params={"person_id": people["Mamma"].id})
    assert [e["label"] for e in r.json()] == ["di mamma"]


def test_modifica_chiusura_e_riapertura(client, people):
    entry_id = client.post("/api/entries", json={"label": "a casa"}).json()["id"]

    # il proprietario puo' correggere
    r = client.patch(
        f"/api/entries/{entry_id}",
        json={"label": "a casa, sul divano", "is_available": True},
    )
    assert r.status_code == 200
    assert r.json()["label"] == "a casa, sul divano"
    assert r.json()["is_available"] is True

    # chiusura
    r = client.patch(f"/api/entries/{entry_id}", json={"end_at": iso(at(hours=2))})
    assert r.json()["end_at"] == iso(at(hours=2))

    # riapertura
    r = client.patch(f"/api/entries/{entry_id}", json={"clear_end": True})
    assert r.json()["end_at"] is None

    # intervallo non valido dopo la modifica
    r = client.patch(f"/api/entries/{entry_id}", json={"end_at": iso(at(hours=-1))})
    assert r.status_code == 422


def test_modifica_vietata_su_voce_altrui(client, people):
    entry_id = client.post("/api/entries", json={"label": "a casa"}).json()["id"]

    r = client.patch(
        f"/api/entries/{entry_id}",
        json={"label": "manomessa"},
        headers=as_person(people["Mamma"]),
    )
    assert r.status_code == 403

    r = client.delete(f"/api/entries/{entry_id}", headers=as_person(people["Mamma"]))
    assert r.status_code == 403


def test_cancellazione(client):
    entry_id = client.post("/api/entries", json={"label": "x"}).json()["id"]
    assert client.delete(f"/api/entries/{entry_id}").status_code == 204
    assert client.delete(f"/api/entries/{entry_id}").status_code == 404
    assert client.patch(f"/api/entries/{entry_id}", json={"label": "y"}).status_code == 404


# --- Permesso delegato (mamma -> Sofia e Giorgia) ------------------------------


def test_creazione_per_conto_della_persona_gestita(client, people, sofia):
    mamma = as_person(people["Mamma"])
    response = client.post(
        "/api/entries",
        json={"person_id": sofia.id, "label": "danza", "start_at": iso(at(hours=1))},
        headers=mamma,
    )
    assert response.status_code == 201
    body = response.json()
    assert body["person_id"] == sofia.id
    assert body["created_by_id"] == people["Mamma"].id

    r = client.get("/api/entries", params={"person_id": sofia.id})
    assert [e["label"] for e in r.json()] == ["danza"]

    # la delega e' visibile a chi costruisce l'interfaccia
    by_name = {p["name"]: p for p in client.get("/api/people").json()}
    assert by_name["Sofia"]["managed_by_id"] == people["Mamma"].id
    assert by_name["Mamma"]["managed_by_id"] is None


def test_creazione_rifiutata_per_persona_non_gestita(client, people, sofia):
    # Luca non gestisce ne' la Nonna ne' Sofia
    for person_id in (people["Nonna"].id, sofia.id):
        r = client.post("/api/entries", json={"person_id": person_id, "label": "x"})
        assert r.status_code == 403

    # la mamma gestisce Sofia, non la Nonna
    r = client.post(
        "/api/entries",
        json={"person_id": people["Nonna"].id, "label": "x"},
        headers=as_person(people["Mamma"]),
    )
    assert r.status_code == 403

    # persona inesistente: stesso 403, non un 500 da foreign key
    r = client.post("/api/entries", json={"person_id": 9999, "label": "x"})
    assert r.status_code == 403

    assert client.get("/api/entries").json() == []


def test_la_persona_gestita_non_inserisce_voci_nemmeno_per_se(client, people, sofia):
    # Sofia non ha una chiave; anche se chiamasse l'API, le sue voci le mette solo la mamma
    r = client.post("/api/entries", json={"label": "x"}, headers=as_person(sofia))
    assert r.status_code == 403
    r = client.post(
        "/api/entries", json={"person_id": sofia.id, "label": "x"}, headers=as_person(sofia)
    )
    assert r.status_code == 403
    r = client.post(
        "/api/entries",
        json={"person_id": people["Mamma"].id, "label": "x"},
        headers=as_person(sofia),
    )
    assert r.status_code == 403

    assert client.get("/api/entries").json() == []


def test_modifica_rifiutata_alla_persona_gestita_se_non_ha_creato_la_voce(
    client, people, sofia
):
    mamma = as_person(people["Mamma"])
    entry_id = client.post(
        "/api/entries", json={"person_id": sofia.id, "label": "danza"}, headers=mamma
    ).json()["id"]

    # la voce e' di Sofia, ma l'ha inserita la mamma: ne' Sofia ne' altri la toccano
    for other in (sofia, people["Luca"]):
        r = client.patch(
            f"/api/entries/{entry_id}", json={"label": "manomessa"}, headers=as_person(other)
        )
        assert r.status_code == 403
        r = client.delete(f"/api/entries/{entry_id}", headers=as_person(other))
        assert r.status_code == 403

    # chi l'ha creata si'
    r = client.patch(f"/api/entries/{entry_id}", json={"label": "nuoto"}, headers=mamma)
    assert r.status_code == 200
    assert r.json()["label"] == "nuoto"
    assert client.delete(f"/api/entries/{entry_id}", headers=mamma).status_code == 204


# --- Luogo -----------------------------------------------------------------


def test_luogo_facoltativo_salvato_e_restituito(client):
    # con luogo: ripulito dagli spazi e restituito
    r = client.post("/api/entries", json={"label": "palestra", "location": "  via Roma 12 "})
    assert r.status_code == 201
    entry_id = r.json()["id"]
    assert r.json()["location"] == "via Roma 12"

    # senza luogo, o con testo vuoto: null
    r = client.post("/api/entries", json={"label": "a casa"})
    assert r.json()["location"] is None
    r = client.post("/api/entries", json={"label": "a casa", "location": "   "})
    assert r.json()["location"] is None

    # riletto dalla lista
    by_id = {e["id"]: e for e in client.get("/api/entries").json()}
    assert by_id[entry_id]["location"] == "via Roma 12"

    # troppo lungo
    r = client.post("/api/entries", json={"label": "x", "location": "a" * 121})
    assert r.status_code == 422


def test_modifica_del_luogo(client):
    entry_id = client.post(
        "/api/entries", json={"label": "palestra", "location": "via Roma 12"}
    ).json()["id"]

    # modifica senza location: invariato
    r = client.patch(f"/api/entries/{entry_id}", json={"label": "piscina"})
    assert r.json()["location"] == "via Roma 12"

    r = client.patch(f"/api/entries/{entry_id}", json={"location": "via Verdi 3"})
    assert r.json()["location"] == "via Verdi 3"

    # testo vuoto: toglie il luogo
    r = client.patch(f"/api/entries/{entry_id}", json={"location": ""})
    assert r.status_code == 200
    assert r.json()["location"] is None
    assert r.json()["label"] == "piscina"


# --- Variazione dal programma fisso ----------------------------------------


def test_is_variation_va_e_torna(client):
    # Default: non e' una variazione.
    r = client.post("/api/entries", json={"label": "palestra"})
    assert r.status_code == 201
    assert r.json()["is_variation"] is False

    # Dichiarata alla creazione, riletta dalla lista e dalla board.
    r = client.post(
        "/api/entries", json={"label": "niente palestra, dal dentista", "is_variation": True}
    )
    assert r.status_code == 201
    entry_id = r.json()["id"]
    assert r.json()["is_variation"] is True
    by_id = {e["id"]: e for e in client.get("/api/entries").json()}
    assert by_id[entry_id]["is_variation"] is True
    board = client.get("/api/board").json()
    current = [row["current"] for row in board["people"] if row["current"]]
    assert any(e["id"] == entry_id and e["is_variation"] for e in current)

    # Si toglie e si rimette con PATCH; senza il campo resta com'e'.
    r = client.patch(f"/api/entries/{entry_id}", json={"is_variation": False})
    assert r.json()["is_variation"] is False
    r = client.patch(f"/api/entries/{entry_id}", json={"label": "dal dentista"})
    assert r.json()["is_variation"] is False
    r = client.patch(f"/api/entries/{entry_id}", json={"is_variation": True})
    assert r.json()["is_variation"] is True
