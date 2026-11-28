"""Promemoria dei compiti: quando parte la notifica e quando non deve partire.

Tutto con l'orologio finto e un invio finto: nessuno `sleep`, nessuna rete.
Le due condizioni in cui *non parte il broadcast* (compito gia' preso in
carico: arriva solo a chi l'ha preso; scadenza passata: non parte niente) sono
il cuore di questi test, perche' sono anche le due che un domani
sembrerebbero un bug. Vedi docs/notifiche.md.

Le notifiche che partono dalle azioni sui compiti (nuovo, preso, fatto) sono
in test_tasks.py.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException
from sqlalchemy import select

from app.config import Settings
from app.devices import revoke_device
from app.models import PushSubscription, Task
from app.push import PushFailed, PushGone, make_sender
from app.reminders import notification_for, run_due_reminders
from tests.conftest import NOW, VAPID_PRIVATE, VAPID_SUBJECT, at


def nuovo_compito(
    db,
    people,
    *,
    remind_at: datetime | None = None,
    due_at: datetime | None = None,
    claimed_by: str | None = None,
    done_at: datetime | None = None,
    title: str = "Andare a prendere le sorelle",
) -> Task:
    task = Task(
        title=title,
        due_at=due_at or at(hours=2),
        remind_at=remind_at,
        claimed_by_id=people[claimed_by].id if claimed_by else None,
        claimed_at=NOW if claimed_by else None,
        done_at=done_at,
        created_by_id=people["Luca"].id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def ricarica(db, task: Task) -> Task:
    db.expire_all()
    return db.get(Task, task.id)


# --- Quando parte ----------------------------------------------------------


def test_promemoria_futuro_non_fa_niente(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    nuovo_compito(db, people, remind_at=at(hours=1))

    assert run_due_reminders(db, clock.now, sender) == 0
    assert sender.inviati == []


def test_promemoria_scaduto_va_a_tutti_i_telefoni(db, people, clock, sender, subscribe):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), due_at=at(hours=2))

    clock.advance(minutes=31)
    assert run_due_reminders(db, clock.now, sender) == 1

    assert sorted(sender.endpoints) == sorted([nonna, mamma])
    assert ricarica(db, task).reminded_at == clock.now


def test_il_creatore_riceve_la_notifica_come_tutti(db, people, clock, sender, subscribe):
    """Chi scrive il compito alle tre vuole il promemoria anche per se'."""
    _, luca = subscribe("Luca", "https://push.example.com/luca")
    nuovo_compito(db, people, remind_at=at(minutes=30))

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert sender.endpoints == [luca]


def test_il_secondo_giro_non_rimanda_niente(db, people, clock, sender, subscribe):
    """E' la protezione dai riavvii: lo scheduler ripassa ogni 30 secondi."""
    subscribe("Nonna")
    nuovo_compito(db, people, remind_at=at(minutes=30))

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert len(sender.inviati) == 1

    clock.advance(minutes=1)
    assert run_due_reminders(db, clock.now, sender) == 0
    assert len(sender.inviati) == 1


def test_testo_della_notifica(db, people, clock, sender, subscribe):
    """L'ora e' in Europe/Rome: il payload non passa da nessun frontend."""
    subscribe("Nonna")
    # 18:00 UTC = 20:00 a Roma in settembre.
    task = nuovo_compito(
        db,
        people,
        remind_at=at(minutes=30),
        due_at=datetime.fromisoformat("2026-09-10T18:00:00+00:00"),
    )

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)

    _, payload = sender.inviati[0]
    assert payload["title"] == "Andare a prendere le sorelle"
    assert payload["body"] == "entro le 20:00 - tocca per prenderlo in carico"
    assert payload["tag"] == f"task-{task.id}"
    assert payload["url"] == "/"


# --- Quando non parte ------------------------------------------------------


def test_compito_gia_preso_in_carico_avvisa_solo_chi_lo_ha_preso(
    db, people, clock, sender, subscribe
):
    """Decisione A: la domanda ha gia' risposta, svegliare tutti sarebbe rumore.

    Ma chi se n'e' preso carico il promemoria lo vuole: arriva solo a lui.
    """
    subscribe("Nonna", "https://push.example.com/nonna")
    subscribe("Luca", "https://push.example.com/luca")
    _, mamma = subscribe("Mamma", "https://push.example.com/mamma")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), claimed_by="Mamma")

    clock.advance(minutes=31)
    assert run_due_reminders(db, clock.now, sender) == 1
    assert sender.endpoints == [mamma]
    _, payload = sender.inviati[0]
    assert payload["tag"] == f"task-{task.id}"
    # Marcato lo stesso: non deve tornare a ogni giro dello scheduler.
    assert ricarica(db, task).reminded_at == clock.now

    clock.advance(minutes=1)
    assert run_due_reminders(db, clock.now, sender) == 0
    assert len(sender.inviati) == 1


def test_chi_ha_preso_in_carico_riceve_su_tutti_i_suoi_telefoni(
    db, people, clock, sender, subscribe
):
    _, primo = subscribe("Mamma", "https://push.example.com/mamma-1")
    _, secondo = subscribe("Mamma", "https://push.example.com/mamma-2")
    subscribe("Nonna", "https://push.example.com/nonna")
    nuovo_compito(db, people, remind_at=at(minutes=30), claimed_by="Mamma")

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert sorted(sender.endpoints) == sorted([primo, secondo])


def test_chi_ha_preso_in_carico_senza_telefono_non_riceve_niente(
    db, people, clock, sender, subscribe
):
    """Il promemoria e' suo e di nessun altro: se non ha un telefono, si perde."""
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), claimed_by="Mamma")

    clock.advance(minutes=31)
    assert run_due_reminders(db, clock.now, sender) == 1
    assert sender.inviati == []
    assert ricarica(db, task).reminded_at == clock.now


def test_scadenza_passata_non_notifica_nemmeno_chi_lo_ha_preso(
    db, people, clock, sender, subscribe
):
    subscribe("Mamma")
    nuovo_compito(
        db, people, remind_at=at(minutes=30), due_at=at(hours=1), claimed_by="Mamma"
    )

    clock.advance(hours=4)
    assert run_due_reminders(db, clock.now, sender) == 1
    assert sender.inviati == []


def test_compito_rilasciato_prima_del_promemoria_notifica(
    db, people, clock, sender, subscribe
):
    """Preso e poi mollato: al momento del promemoria manca ancora un volontario."""
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), claimed_by="Mamma")
    task.claimed_by_id = None
    task.claimed_at = None
    db.commit()

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert len(sender.inviati) == 1


def test_scadenza_gia_passata_non_notifica(db, people, clock, sender, subscribe):
    """Decisione B: il server e' stato fermo, una notifica in ritardo e' peggio di niente."""
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), due_at=at(hours=1))

    clock.advance(hours=4)  # il VPS e' tornato su a cose fatte
    assert run_due_reminders(db, clock.now, sender) == 1
    assert sender.inviati == []
    assert ricarica(db, task).reminded_at == clock.now


def test_compito_gia_fatto_non_notifica(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30), done_at=NOW)

    clock.advance(minutes=31)
    assert run_due_reminders(db, clock.now, sender) == 0
    assert sender.inviati == []
    # Nemmeno marcato: non e' mai stato preso in considerazione.
    assert ricarica(db, task).reminded_at is None


def test_compito_senza_promemoria_non_viene_mai_considerato(
    db, people, clock, sender, subscribe
):
    subscribe("Nonna")
    nuovo_compito(db, people, remind_at=None)

    clock.advance(days=7)
    assert run_due_reminders(db, clock.now, sender) == 0
    assert sender.inviati == []


# --- Chi e' raggiungibile --------------------------------------------------


def test_dispositivo_revocato_non_riceve(db, people, clock, sender, subscribe):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    subscribe("Mamma", "https://push.example.com/mamma")
    revocato = db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint.contains("mamma"))
    )
    revoke_device(db, revocato.device_id, NOW)
    nuovo_compito(db, people, remind_at=at(minutes=30))

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert sender.endpoints == [nonna]


def test_persona_disattivata_non_riceve(db, people, clock, sender, subscribe):
    _, nonna = subscribe("Nonna", "https://push.example.com/nonna")
    subscribe("Mamma", "https://push.example.com/mamma")
    people["Mamma"].is_active = False
    db.commit()
    nuovo_compito(db, people, remind_at=at(minutes=30))

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)
    assert sender.endpoints == [nonna]


# --- Errori di consegna ----------------------------------------------------


def test_sottoscrizione_morta_viene_cancellata(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30))
    sender.fallisci_con = PushGone("410")

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)

    db.expire_all()
    assert list(db.scalars(select(PushSubscription))) == []
    assert ricarica(db, task).reminded_at == clock.now


def test_errore_temporaneo_lascia_la_riga_e_perde_la_notifica(
    db, people, clock, sender, subscribe
):
    """Al massimo una volta: meglio perderla che rimandarla a ogni giro."""
    subscribe("Nonna")
    task = nuovo_compito(db, people, remind_at=at(minutes=30))
    sender.fallisci_con = PushFailed("503")

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)

    db.expire_all()
    assert len(list(db.scalars(select(PushSubscription)))) == 1
    assert ricarica(db, task).reminded_at == clock.now


def test_ultimo_invio_aggiornato_solo_se_consegnata(db, people, clock, sender, subscribe):
    subscribe("Nonna")
    nuovo_compito(db, people, remind_at=at(minutes=30))

    clock.advance(minutes=31)
    run_due_reminders(db, clock.now, sender)

    db.expire_all()
    (riga,) = list(db.scalars(select(PushSubscription)))
    assert riga.last_sent_at == clock.now


# --- L'adattatore vero verso pywebpush -------------------------------------


def impostazioni_push() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        vapid_public_key="B" + "a" * 86,
        vapid_private_key=VAPID_PRIVATE,
        vapid_subject=VAPID_SUBJECT,
    )


def test_make_sender_passa_i_dati_giusti_a_pywebpush(monkeypatch):
    """L'unico punto in cui si guarda la libreria vera, senza uscire in rete."""
    chiamate = []
    monkeypatch.setattr("app.push.webpush", lambda **kwargs: chiamate.append(kwargs))

    subscription = PushSubscription(
        endpoint="https://web.push.apple.com/abc",
        p256dh_key="chiave-pubblica-del-browser",
        auth_key="segreto",
    )
    payload = {"title": "Prova", "body": "ciao"}
    make_sender(impostazioni_push())(subscription, payload)

    (kwargs,) = chiamate
    assert kwargs["subscription_info"] == {
        "endpoint": "https://web.push.apple.com/abc",
        "keys": {"p256dh": "chiave-pubblica-del-browser", "auth": "segreto"},
    }
    assert kwargs["data"] == '{"title": "Prova", "body": "ciao"}'
    assert kwargs["vapid_claims"] == {"sub": VAPID_SUBJECT}
    assert kwargs["vapid_private_key"] == VAPID_PRIVATE
    assert kwargs["ttl"] > 0


def test_ogni_invio_riceve_claims_suoi(monkeypatch):
    """pywebpush scrive `aud` dentro i claims: riusare il dizionario firmerebbe
    la seconda notifica per il destinatario della prima."""
    chiamate = []

    def finto(**kwargs):
        # Come fa pywebpush: sporca il dizionario che ha ricevuto.
        kwargs["vapid_claims"]["aud"] = kwargs["subscription_info"]["endpoint"]
        chiamate.append(kwargs["vapid_claims"])

    monkeypatch.setattr("app.push.webpush", finto)
    send = make_sender(impostazioni_push())

    for host in ("https://apple.example.com/1", "https://google.example.com/2"):
        send(PushSubscription(endpoint=host, p256dh_key="k", auth_key="a"), {"t": 1})

    assert chiamate[0]["aud"] != chiamate[1]["aud"]


@pytest.mark.parametrize(
    "status, atteso",
    [(404, PushGone), (410, PushGone), (500, PushFailed), (None, PushFailed)],
)
def test_gli_errori_del_push_service_diventano_le_nostre_eccezioni(
    monkeypatch, status, atteso
):
    def esplode(**_):
        response = None if status is None else SimpleNamespace(status_code=status, text="")
        raise WebPushException("errore", response=response)

    monkeypatch.setattr("app.push.webpush", esplode)
    send = make_sender(impostazioni_push())

    with pytest.raises(atteso):
        send(PushSubscription(endpoint="https://x/1", p256dh_key="k", auth_key="a"), {})


def test_notification_for_non_dipende_dal_database(db, people):
    """Il payload si costruisce da un Task e basta: comodo da leggere nei log."""
    task = nuovo_compito(
        db, people, due_at=datetime.fromisoformat("2026-09-10T17:30:00+00:00")
    )
    assert notification_for(task)["body"] == "entro le 19:30 - tocca per prenderlo in carico"
