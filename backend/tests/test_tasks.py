from tests.conftest import NOW, as_person, at, iso


def _task(client, title="Prendere le sorelle", due=None, remind=None):
    payload = {"title": title, "due_at": iso(due or at(hours=10))}
    if remind is not None:
        payload["remind_at"] = iso(remind)
    r = client.post("/api/tasks", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_creazione(client, people):
    task = _task(client, remind=at(hours=9))
    assert task["claimed_by_id"] is None
    assert task["done_at"] is None
    assert task["created_by_id"] == people["Luca"].id
    assert task["remind_at"] == iso(at(hours=9))


def test_promemoria_dopo_la_scadenza_rifiutato(client):
    r = client.post(
        "/api/tasks",
        json={"title": "x", "due_at": iso(at(hours=1)), "remind_at": iso(at(hours=2))},
    )
    assert r.status_code == 422


def test_claim_e_conflitto(client, people):
    task_id = _task(client)["id"]
    mamma = people["Mamma"]

    r = client.post(f"/api/tasks/{task_id}/claim")
    assert r.status_code == 200
    assert r.json()["claimed_by_id"] == people["Luca"].id
    assert r.json()["claimed_at"] == iso(NOW)

    # idempotente per la stessa persona
    assert client.post(f"/api/tasks/{task_id}/claim").status_code == 200

    # qualcun altro arriva secondo
    r = client.post(f"/api/tasks/{task_id}/claim", headers=as_person(mamma))
    assert r.status_code == 409

    # chiunque puo' rilasciare, poi Mamma lo prende
    assert client.post(f"/api/tasks/{task_id}/unclaim", headers=as_person(mamma)).status_code == 200
    r = client.post(f"/api/tasks/{task_id}/claim", headers=as_person(mamma))
    assert r.json()["claimed_by_id"] == mamma.id


def test_completamento(client, clock, people):
    task_id = _task(client)["id"]
    clock.advance(hours=1)

    r = client.post(f"/api/tasks/{task_id}/done", headers=as_person(people["Nonna"]))
    assert r.status_code == 200
    body = r.json()
    assert body["done_at"] == iso(at(hours=1))
    # nessuno l'aveva preso: attribuito a chi lo chiude
    assert body["claimed_by_id"] == people["Nonna"].id

    # dopo il completamento claim e unclaim sono bloccati
    assert client.post(f"/api/tasks/{task_id}/claim").status_code == 409
    assert client.post(f"/api/tasks/{task_id}/unclaim").status_code == 409


def test_lista_esclude_i_completati(client):
    _task(client, "aperto", due=at(hours=3))
    done_id = _task(client, "chiuso", due=at(hours=1))["id"]
    client.post(f"/api/tasks/{done_id}/done")

    assert [t["title"] for t in client.get("/api/tasks").json()] == ["aperto"]
    r = client.get("/api/tasks", params={"include_done": "true"})
    assert [t["title"] for t in r.json()] == ["chiuso", "aperto"]


def test_cancellazione(client):
    task_id = _task(client)["id"]
    assert client.delete(f"/api/tasks/{task_id}").status_code == 204
    assert client.delete(f"/api/tasks/{task_id}").status_code == 404


# --- Notifiche sulle azioni (nuovo / preso / fatto) ------------------------
#
# L'invio e' il FakeSender di conftest.py, gia' agganciato al `client`: le
# route ricevono il `Sender` via dependency e non sanno che non c'e' rete.


def _payloads(sender) -> list[dict]:
    return [payload for _, payload in sender.inviati]


def test_nuovo_compito_avvisa_tutti_i_telefoni(client, people, sender, subscribe):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    _, luca = subscribe("Luca", "https://push.example.com/luca")

    # 18:00 UTC = 20:00 a Roma in settembre.
    task = _task(client, "Prendere le sorelle", due=NOW.replace(hour=18))

    assert sorted(sender.endpoints) == sorted([nonna, mamma, luca])
    payload = _payloads(sender)[0]
    assert payload == {
        "title": "Nuovo compito",
        "body": "Prendere le sorelle — entro le 20:00",
        "url": "/",
        "tag": f"task-{task['id']}-new",
    }


def test_nuovo_compito_senza_telefoni_non_rompe_niente(client, sender):
    assert _task(client)["id"] > 0
    assert sender.inviati == []


def test_claim_avvisa_tutti(client, people, sender, subscribe):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    task_id = _task(client, "Prendere le sorelle")["id"]
    sender.inviati.clear()

    r = client.post(f"/api/tasks/{task_id}/claim", headers=as_person(people["Mamma"]))
    assert r.status_code == 200

    assert sorted(sender.endpoints) == sorted([nonna, mamma])
    payload = _payloads(sender)[0]
    assert payload["title"] == "Prendere le sorelle"
    assert payload["body"] == "se ne occupa Mamma"
    assert payload["tag"] == f"task-{task_id}-claim"


def test_claim_ripetuto_o_rifiutato_non_rimanda(client, people, sender, subscribe):
    subscribe("Nonna")
    task_id = _task(client)["id"]
    client.post(f"/api/tasks/{task_id}/claim")
    sender.inviati.clear()

    # Stessa persona che ritocca: idempotente, silenzioso.
    assert client.post(f"/api/tasks/{task_id}/claim").status_code == 200
    # Qualcun altro in ritardo: 409, silenzioso.
    r = client.post(f"/api/tasks/{task_id}/claim", headers=as_person(people["Mamma"]))
    assert r.status_code == 409
    # Rilasciare non avvisa nessuno.
    assert client.post(f"/api/tasks/{task_id}/unclaim").status_code == 200
    assert sender.inviati == []


def test_fatto_avvisa_tutti_con_il_nome_di_chi_lo_ha_fatto(
    client, people, sender, subscribe
):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    task_id = _task(client, "Prendere le sorelle")["id"]
    client.post(f"/api/tasks/{task_id}/claim", headers=as_person(people["Mamma"]))
    sender.inviati.clear()

    r = client.post(f"/api/tasks/{task_id}/done", headers=as_person(people["Mamma"]))
    assert r.status_code == 200

    assert sorted(sender.endpoints) == sorted([nonna, mamma])
    payload = _payloads(sender)[0]
    assert payload["title"] == "Prendere le sorelle"
    assert payload["body"] == "fatto da Mamma"
    assert payload["tag"] == f"task-{task_id}-done"


def test_fatto_senza_claim_attribuisce_a_chi_chiude_anche_nella_notifica(
    client, people, sender, subscribe
):
    subscribe("Luca")
    task_id = _task(client)["id"]
    sender.inviati.clear()

    client.post(f"/api/tasks/{task_id}/done", headers=as_person(people["Nonna"]))
    assert _payloads(sender)[0]["body"] == "fatto da Nonna"


def test_fatto_due_volte_avvisa_una_volta_sola(client, sender, subscribe):
    subscribe("Nonna")
    task_id = _task(client)["id"]
    sender.inviati.clear()

    client.post(f"/api/tasks/{task_id}/done")
    client.post(f"/api/tasks/{task_id}/done")
    assert len(sender.inviati) == 1
