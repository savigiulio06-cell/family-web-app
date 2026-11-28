from tests.conftest import NOW, as_person, at, iso


def _entry(client, person, label, start, end=None, available=False):
    payload = {
        "label": label,
        "start_at": iso(start),
        "is_available": available,
    }
    if end is not None:
        payload["end_at"] = iso(end)
    r = client.post("/api/entries", json=payload, headers=as_person(person))
    assert r.status_code == 201, r.text
    return r.json()


def _row(board, name):
    return next(row for row in board["people"] if row["person"]["name"] == name)


def test_board_stati_e_prossime_voci(client, people):
    luca, mamma, nonna = people["Luca"], people["Mamma"], people["Nonna"]

    # Luca: a casa da ieri (aperta, disponibile) + quattro voci future
    _entry(client, luca, "a casa", at(days=-1), available=True)
    for h in (5, 2, 8, 30):
        _entry(client, luca, f"tra {h}h", at(hours=h), at(hours=h + 1))
    # Mamma: palestra in corso; una voce passata gia' finita non conta
    _entry(client, mamma, "spesa", at(hours=-3), at(hours=-2))
    _entry(client, mamma, "palestra", at(hours=-1), at(hours=1))
    # Nonna: niente

    board = client.get("/api/board").json()
    assert board["now"] == iso(NOW)

    g = _row(board, "Luca")
    assert g["status"] == "available"
    assert g["current"]["label"] == "a casa"
    assert [e["label"] for e in g["upcoming"]] == ["tra 2h", "tra 5h", "tra 8h"]

    m = _row(board, "Mamma")
    assert m["status"] == "busy"
    assert m["current"]["label"] == "palestra"
    assert m["upcoming"] == []

    n = _row(board, "Nonna")
    assert n["status"] == "free"
    assert n["current"] is None


def test_voce_piu_recente_vince_su_quella_aperta(client, people):
    luca = people["Luca"]
    _entry(client, luca, "a casa", at(days=-1))
    _entry(client, luca, "in giardino", at(minutes=-10))
    board = client.get("/api/board").json()
    assert _row(board, "Luca")["current"]["label"] == "in giardino"


def test_board_segue_l_orologio(client, clock, people):
    _entry(client, people["Mamma"], "palestra", at(hours=-1), at(hours=1))
    assert _row(client.get("/api/board").json(), "Mamma")["status"] == "busy"

    clock.advance(hours=2)
    board = client.get("/api/board").json()
    assert board["now"] == iso(at(hours=2))
    assert _row(board, "Mamma")["status"] == "free"


def test_board_include_compiti_aperti_in_ordine_di_scadenza(client):
    client.post("/api/tasks", json={"title": "dopo", "due_at": iso(at(hours=5))})
    client.post("/api/tasks", json={"title": "prima", "due_at": iso(at(hours=2))})
    done_id = client.post("/api/tasks", json={"title": "fatto", "due_at": iso(at(hours=1))}).json()["id"]
    client.post(f"/api/tasks/{done_id}/done")

    board = client.get("/api/board").json()
    assert [t["title"] for t in board["open_tasks"]] == ["prima", "dopo"]
