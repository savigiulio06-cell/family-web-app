"""Le case e la cambusa: lista fissa, checklist condivisa senza proprieta'.

La cambusa segue la fiducia familiare dei compiti, non le regole delle voci:
chiunque aggiunge, spunta, rinomina e toglie. E un prodotto spuntato resta
in lista: e' un promemoria, non una cosa da fare che sparisce.
"""

from tests.conftest import NOW, as_person, at, iso


def _product(client, house_id, name="Carta igienica", headers=None):
    r = client.post(f"/api/houses/{house_id}/products", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# --- Case ------------------------------------------------------------------


def test_le_case_sono_quelle_del_seed(client):
    houses = client.get("/api/houses").json()
    assert [h["name"] for h in houses] == ["Casa al mare", "Casa in collina", "Casa in montagna"]
    assert [h["slug"] for h in houses] == ["casa-al-mare", "casa-in-collina", "casa-in-montagna"]
    # La casa di citta' non si prenota: non esiste proprio.
    assert not any("Casa di città" == h["name"] for h in houses)


def test_casa_inesistente(client):
    assert client.get("/api/houses/9999/products").status_code == 404
    r = client.post("/api/houses/9999/products", json={"name": "Acqua"})
    assert r.status_code == 404


# --- Cambusa ---------------------------------------------------------------


def test_cambusa_vuota_all_inizio(client, houses):
    for house in houses.values():
        assert client.get(f"/api/houses/{house.id}/products").json() == []


def test_aggiunta_spunta_rinomina_e_rimozione(client, clock, people, houses):
    house_id = houses["Casa al mare"].id
    product = _product(client, house_id, "  Carta igienica ")
    assert product["name"] == "Carta igienica"
    assert product["house_id"] == house_id
    assert product["is_checked"] is False
    assert product["updated_by_id"] == people["Luca"].id
    assert product["updated_at"] == iso(NOW)
    product_id = product["id"]

    # Spunta la mamma, che non l'ha inserito: la cambusa e' di tutti.
    clock.advance(hours=1)
    r = client.patch(
        f"/api/houses/{house_id}/products/{product_id}",
        json={"is_checked": True},
        headers=as_person(people["Mamma"]),
    )
    assert r.status_code == 200
    assert r.json()["is_checked"] is True
    assert r.json()["updated_by_id"] == people["Mamma"].id
    assert r.json()["updated_at"] == iso(at(hours=1))
    assert r.json()["name"] == "Carta igienica"

    # Spuntato resta in lista: e' un promemoria persistente.
    listed = client.get(f"/api/houses/{house_id}/products").json()
    assert [(p["name"], p["is_checked"]) for p in listed] == [("Carta igienica", True)]

    # Rinomina la nonna, senza toccare il check.
    r = client.patch(
        f"/api/houses/{house_id}/products/{product_id}",
        json={"name": "Carta igienica (4 rotoli)"},
        headers=as_person(people["Nonna"]),
    )
    assert r.json()["name"] == "Carta igienica (4 rotoli)"
    assert r.json()["is_checked"] is True

    # Si toglie la spunta.
    r = client.patch(f"/api/houses/{house_id}/products/{product_id}", json={"is_checked": False})
    assert r.json()["is_checked"] is False

    # Toglie chiunque.
    r = client.delete(
        f"/api/houses/{house_id}/products/{product_id}", headers=as_person(people["Mamma"])
    )
    assert r.status_code == 204
    assert client.delete(f"/api/houses/{house_id}/products/{product_id}").status_code == 404
    assert client.get(f"/api/houses/{house_id}/products").json() == []


def test_lista_nell_ordine_di_inserimento(client, houses):
    house_id = houses["Casa in montagna"].id
    for name in ("Legna", "Sale grosso", "Caffè"):
        _product(client, house_id, name)
    names = [p["name"] for p in client.get(f"/api/houses/{house_id}/products").json()]
    assert names == ["Legna", "Sale grosso", "Caffè"]


def test_liste_separate_per_casa(client, houses):
    mare, montagna = houses["Casa al mare"].id, houses["Casa in montagna"].id
    _product(client, mare, "Crema solare")
    _product(client, montagna, "Legna")
    assert [p["name"] for p in client.get(f"/api/houses/{mare}/products").json()] == ["Crema solare"]
    assert [p["name"] for p in client.get(f"/api/houses/{montagna}/products").json()] == ["Legna"]


def test_prodotto_di_un_altra_casa_non_trovato(client, houses):
    mare, montagna = houses["Casa al mare"].id, houses["Casa in montagna"].id
    product_id = _product(client, mare)["id"]
    r = client.patch(f"/api/houses/{montagna}/products/{product_id}", json={"is_checked": True})
    assert r.status_code == 404
    assert client.delete(f"/api/houses/{montagna}/products/{product_id}").status_code == 404
    # Nel suo posto c'e' ancora, intatto.
    assert client.get(f"/api/houses/{mare}/products").json()[0]["is_checked"] is False


def test_validazioni(client, houses):
    house_id = houses["Casa al mare"].id
    assert client.post(f"/api/houses/{house_id}/products", json={"name": "   "}).status_code == 422
    assert client.post(f"/api/houses/{house_id}/products", json={"name": "a" * 81}).status_code == 422
    product_id = _product(client, house_id)["id"]
    r = client.patch(f"/api/houses/{house_id}/products/{product_id}", json={"name": ""})
    assert r.status_code == 422


def test_la_cambusa_non_manda_notifiche(client, houses, sender, subscribe):
    subscribe("Nonna")
    subscribe("Mamma")
    house_id = houses["Casa al mare"].id
    product_id = _product(client, house_id)["id"]
    client.patch(f"/api/houses/{house_id}/products/{product_id}", json={"is_checked": True})
    client.delete(f"/api/houses/{house_id}/products/{product_id}")
    assert sender.inviati == []
