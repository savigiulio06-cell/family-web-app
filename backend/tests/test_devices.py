"""Script `python -m app.devices`: chiavi, elenco, revoca."""

import pytest

from app.devices import DeviceError, device_state, revoke_device, run
from app.models import Device
from app.security import KEY_LENGTH, hash_secret, normalize_key
from tests.conftest import NOW, at


def test_new_stampa_una_chiave_valida_e_crea_il_dispositivo(db, people):
    output = run(["new", "--person", "Nonna", "--label", "iPhone di Nonna"], db)

    assert "Dispositivo #" in output
    assert "iPhone di Nonna" in output

    stampata = next(riga.strip() for riga in output.splitlines() if riga.startswith("    "))
    key = normalize_key(stampata)
    assert key is not None and len(key) == KEY_LENGTH

    device = db.query(Device).one()
    assert device.person_id == people["Nonna"].id
    assert device.key_hash == hash_secret(key)
    assert device.token_hash is None
    assert device.consumed_at is None
    assert device.revoked_at is None


def test_new_su_persona_inesistente_o_disattivata(db, people):
    with pytest.raises(DeviceError):
        run(["new", "--person", "Zio"], db)

    people["Nonna"].is_active = False
    db.commit()
    with pytest.raises(DeviceError):
        run(["new", "--person", "Nonna"], db)


def test_list_mostra_i_tre_stati(db, people, new_key):
    non_usata, _ = new_key("Mamma", "iPhone di Mamma")
    attivo, _ = new_key("Luca", "iPhone di Luca")
    revocato, _ = new_key("Nonna", "iPhone di Nonna")

    attivo.consumed_at = NOW
    attivo.last_seen_at = NOW
    db.commit()
    revoke_device(db, revocato.id, at(days=1))

    output = run(["list"], db)
    righe = output.splitlines()
    assert righe[0].split() == ["id", "persona", "etichetta", "stato", "ultimo", "accesso"]
    assert len(righe) == 4

    assert device_state(non_usata) == "chiave non ancora usata"
    assert device_state(attivo).startswith("attivo dal ")
    assert device_state(revocato).startswith("revocato il ")
    assert "iPhone di Nonna" in output


def test_list_senza_dispositivi(db, people):
    assert "Nessun dispositivo" in run(["list"], db)


def test_revoke_e_idempotente(db, new_key):
    device, _ = new_key("Nonna")

    run(["revoke", str(device.id)], db)
    db.refresh(device)
    prima = device.revoked_at
    assert prima is not None

    run(["revoke", str(device.id)], db)
    db.refresh(device)
    assert device.revoked_at == prima


def test_revoke_di_un_id_inesistente(db, people):
    with pytest.raises(DeviceError):
        run(["revoke", "999"], db)
