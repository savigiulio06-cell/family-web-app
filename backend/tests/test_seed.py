from sqlalchemy import select

from app.models import House, Person
from app.seed import seed_houses, seed_people


def test_seed_inserisce_sofia_e_giorgia_gestite_dalla_mamma(db):
    added = seed_people(db)
    assert added == ["Luca", "Papà", "Mamma", "Nonno", "Nonna", "Sofia", "Giorgia"]

    by_name = {p.name: p for p in db.scalars(select(Person))}
    assert by_name["Sofia"].managed_by_id == by_name["Mamma"].id
    assert by_name["Giorgia"].managed_by_id == by_name["Mamma"].id
    others = set(by_name) - {"Sofia", "Giorgia"}
    assert all(by_name[name].managed_by_id is None for name in others)

    # idempotente
    assert seed_people(db) == []


def test_seed_segna_i_nonni_come_proprietari_delle_case(db):
    seed_people(db)
    by_name = {p.name: p for p in db.scalars(select(Person))}
    owners = {name for name, p in by_name.items() if p.is_house_owner}
    assert owners == {"Nonno", "Nonna"}


def test_seed_allinea_il_flag_di_chi_esiste_gia(db):
    # Come in produzione: le persone c'erano prima delle case, il flag arriva dopo.
    db.add_all([Person(name="Nonna", color="#7C3AED"), Person(name="Luca", color="#2563EB")])
    db.commit()
    added = seed_people(db)
    assert "Nonna" not in added and "Luca" not in added

    by_name = {p.name: p for p in db.scalars(select(Person))}
    assert by_name["Nonna"].is_house_owner is True
    assert by_name["Luca"].is_house_owner is False


def test_seed_inserisce_le_tre_case(db):
    assert seed_houses(db) == ["Casa al mare", "Casa in collina", "Casa in montagna"]
    houses = list(db.scalars(select(House).order_by(House.id)))
    assert [h.slug for h in houses] == ["casa-al-mare", "casa-in-collina", "casa-in-montagna"]
    # La casa di citta', la residenza, non e' una casa da prenotare.
    assert not any(h.name == "Casa di città" for h in houses)
    # idempotente
    assert seed_houses(db) == []
