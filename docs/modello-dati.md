# Modello dati e API — Fase 1

Riferimento per chi costruisce il frontend (Fase 2), l'accesso (Fase 3) e le
notifiche (Fase 4). Il codice sorgente e' in `backend/app/models.py`
(tabelle), `backend/app/schemas.py` (JSON in/out) e `backend/app/routers/`.

## Convenzioni

- **Tempo**: ogni datetime e' salvato e restituito in UTC (`...Z`). In ingresso
  un datetime senza fuso orario viene rifiutato con 422. La conversione a
  Europe/Rome e' compito del client.
- **Identita'**: ogni chiamata a `/api/*` avviene "come" una persona. Dalla
  Fase 3 la persona arriva dal token del dispositivo
  (`Authorization: Bearer ...`, tabella `devices`); l'header `X-Person-Id`
  resta solo fuori produzione, per curl, `/docs` e i test. Punto di ingresso
  unico: `get_current_person` in `app/auth.py`. Dettagli in
  [accesso.md](accesso.md).
- **Fiducia familiare**: solo sui compiti. Chiunque puo' prenderli in carico
  (`claim`), rilasciarli (`unclaim`) o segnarli fatti (`done`), anche se non
  li ha creati o presi lui. Sulle **voci di stato/impegno** invece ognuno
  gestisce solo le proprie: `POST /entries` crea una voce del chiamante, oppure
  (con `person_id`) di una persona che il chiamante **gestisce**
  (`people.managed_by_id`: la mamma per Sofia e Giorgia); per chiunque altro
  **403**. `PATCH` e `DELETE` rispondono **403** se la voce non e' stata
  inserita dal chiamante (`created_by_id`). Si registra chi ha creato cosa
  (`created_by_id`), anche per i compiti.
- **Nomi**: identificatori in inglese nel codice e nelle API, testi per le
  persone in italiano.

## Tabelle

Le tabelle delle case (`houses`, `bookings`, `booking_participants`,
`house_products`) e i loro endpoint sono in [case.md](case.md), Fase 7.

### `people` — membri della famiglia
| campo | tipo | note |
|---|---|---|
| id | int | |
| name | str(50) | unico |
| color | str(7) | esadecimale, per la board |
| is_active | bool | una persona disattivata sparisce dalla board |
| managed_by_id | FK people? | chi inserisce le voci di questa persona al posto suo; `null` = lei stessa |
| is_house_owner | bool | proprietario delle case (Nonno e Nonna): puo' dare la priorita' a una prenotazione, vedi [case.md](case.md) |
| created_at | datetime | |

Le persone si inseriscono con `python -m app.seed` (idempotente). Nessuna
registrazione dall'app.

**Persone gestite.** Sofia e Giorgia compaiono sulla board con i loro
impegni ma non usano l'app: nessun account, nessuna chiave. Le loro voci le
inserisce **solo la mamma** (`managed_by_id` = Mamma, impostato dal seed):
nessun altro familiare, e nemmeno Sofia o Giorgia stesse. E' l'unica delega
prevista. Vale solo per la creazione: una voce inserita dalla mamma la
modificano e cancellano solo lei (`created_by_id`). Colonna aggiunta dalla
migrazione `c060d16b36e2`.

### `entries` — voci di stato o impegno
| campo | tipo | note |
|---|---|---|
| id | int | |
| person_id | FK people | di chi e' la voce |
| label | str(120) | l'attivita': "palestra", "a casa, sul divano" |
| location | str(120)? | luogo, se distinto dall'attivita': "via Roma 12"; `null` = non indicato |
| start_at | datetime | "adesso" = istante di creazione |
| end_at | datetime? | `null` = voce aperta, finche' non viene chiusa o sostituita |
| is_available | bool | "sono impegnato ma disponibile per un compito" |
| is_variation | bool | dichiarata a mano da chi la inserisce: "questa settimana devio dal programma fisso" (vedi `weekly_slots`); nessun confronto automatico |
| created_by_id | FK people | chi l'ha inserita: la persona stessa, o la mamma per Sofia e Giorgia; l'unico che puo' modificarla o cancellarla |
| created_at, updated_at | datetime | |

`location` e' facoltativo: molte voci non hanno un luogo da distinguere
("a casa"). In ingresso un testo vuoto vale come `null`; in `PATCH`, omettere
il campo lo lascia com'e' e `""` lo toglie. Le voci create prima della
migrazione `c060d16b36e2` hanno `location` nullo: il luogo gia' scritto dentro
`label` non viene spostato.

Lo stato di una voce (in corso, futura, passata) **non si salva**: si calcola
dall'istante corrente. Una voce e' *in corso* se `start_at <= now` e
(`end_at` e' nullo oppure `end_at > now`).

### `weekly_slots` — programma fisso settimanale
| campo | tipo | note |
|---|---|---|
| id | int | |
| person_id | FK people | di chi e' l'impegno |
| weekday | int | 0 = lunedi' ... 6 = domenica, come `datetime.weekday()` |
| label | str(120) | l'attivita': "nuoto", "dai nonni" |
| location | str(120)? | luogo facoltativo |
| start_time, end_time | time? | **ora locale, senza fuso** ("18:00"): e' un orario che si ripete ogni settimana all'ora di casa, non un istante. Convertirlo in UTC lo farebbe slittare al cambio dell'ora legale. E' l'unica eccezione alla convenzione UTC. Entrambi facoltativi ("sabato: dai nonni") |
| created_by_id | FK people | chi l'ha inserito; l'unico che puo' modificarlo o cancellarlo |
| created_at | datetime | |

Un impegno fisso **non genera voci** e non viene confrontato con le voci: e'
un promemoria di "come vanno di solito le cose". Chi inserisce una voce diversa
dal solito lo segnala a mano con `entries.is_variation`, e la board mostra
l'avviso "Ci sono variazioni al programma di questa settimana". Stesse regole
di permesso delle voci, condivise in `app/permissions.py`: si crea per se' o
per chi si gestisce, si modifica e cancella solo cio' che si e' inserito.

### `tasks` — compiti condivisi (una tantum)
| campo | tipo | note |
|---|---|---|
| id | int | |
| title | str(120) | |
| notes | text? | |
| due_at | datetime | quando va fatto |
| remind_at | datetime? | quando parte la notifica broadcast; deve precedere `due_at` |
| claimed_by_id | FK people? | chi ha detto "ci vado io" |
| claimed_at | datetime? | |
| done_at | datetime? | `null` = aperto |
| reminded_at | datetime? | promemoria **gestito**: vale anche quando la notifica non e' partita (vedi [notifiche.md](notifiche.md)) |
| recurring_task_id | FK recurring_tasks? | il modello da cui e' stato generato; `null` = creato a mano. `ON DELETE SET NULL` |
| created_by_id | FK people | |
| created_at | datetime | |

Un compito generato da un modello ricorrente e' un compito come gli altri:
si prende, si chiude e si cancella allo stesso modo.

### `recurring_tasks` — compiti che tornano ogni settimana
| campo | tipo | note |
|---|---|---|
| id | int | |
| weekday | int | 0 = lunedi' ... 6 = domenica, come `weekly_slots` |
| title | str(120) | |
| notes | text? | |
| due_time | time | ora locale di casa (Europe/Rome), non UTC |
| remind_time | time? | ora locale del promemoria; deve precedere `due_time` |
| last_generated_on | date? | giorno di casa dell'ultima generazione (o rinuncia): rende idempotente lo scheduler |
| created_by_id | FK people | diventa il `created_by_id` dei compiti generati |
| created_at | datetime | |

Non e' un compito ma il modello da cui ne nasce uno: una riga per giorno
("lunedi' e giovedi'" sono due righe), con orari locali per la stessa ragione
di `weekly_slots` (non slittano al cambio dell'ora). A ogni giro lo scheduler
(`generate_recurring_tasks` in `app/reminders.py`) prende i modelli del giorno
di casa non ancora generati oggi e:

- **prima delle 7:00** non fa niente, cosi' la notifica non arriva di notte;
  un compito che scade prima delle 7 si genera invece da mezzanotte;
- se **l'ora del compito e' gia' passata** non genera niente e marca lo stesso
  il giorno (stesso criterio dei promemoria: meglio niente che in ritardo); il
  compito torna la settimana dopo;
- altrimenti crea una riga `tasks` normale, con `due_at` e `remind_at`
  calcolati da quelle ore di oggi e `recurring_task_id` valorizzato, e manda la
  stessa notifica "Nuovo compito" di un compito creato a mano.

La marcatura e il compito nascono nella stessa transazione, con lo stesso
compare-and-set dei promemoria. Fiducia familiare: chiunque crea e cancella.
Cancellare il modello ferma le generazioni future e lascia i compiti gia'
generati. Non si modifica: si cancella e si ricrea. Notifiche in
[notifiche.md](notifiche.md) §3ter.

### `devices` — telefoni
| campo | tipo | note |
|---|---|---|
| id | int | |
| person_id | FK people | |
| label | str(80)? | "iPhone di Nonna" |
| key_hash | str(128) | hash della chiave monouso consegnata a mano; unico |
| token_hash | str(128)? | hash del token persistente ricevuto al primo uso; unico |
| consumed_at | datetime? | quando la chiave e' stata usata |
| last_seen_at | datetime? | |
| revoked_at | datetime? | per disattivare un telefono perso |
| created_at | datetime | |

Creata in Fase 1 e usata in Fase 3 senza migrazioni. Le righe si creano con
`python -m app.devices new`; `revoke` spegne un telefono perso. Flusso completo
in [accesso.md](accesso.md).

### `push_subscriptions` — recapiti per le notifiche
| campo | tipo | note |
|---|---|---|
| id | int | |
| device_id | FK devices | una riga per telefono; revocare il dispositivo spegne anche le notifiche |
| endpoint | text | URL del push service (Apple, Google); unico, puo' superare i 255 caratteri |
| p256dh_key | str(128) | chiave pubblica del browser |
| auth_key | str(64) | segreto di autenticazione del browser |
| created_at | datetime | |
| last_sent_at | datetime? | ultima notifica consegnata |

Legata al dispositivo e non alla persona: chi ha due telefoni riceve su
entrambi, e la revoca della Fase 3 li esclude senza codice in piu'. Dettagli
in [notifiche.md](notifiche.md).

## Endpoint

Tutti sotto `/api`; tutti richiedono l'identita' del chiamante tranne
`POST /auth/redeem`, che serve proprio a ottenerla. Documentazione interattiva
su `/docs` a server avviato.

| metodo e percorso | cosa fa |
|---|---|
| `POST /auth/redeem` | consuma una chiave monouso e restituisce il token del dispositivo; **unico endpoint senza identita'** |
| `GET /auth/me` | la persona del chiamante; il frontend lo usa all'avvio |
| `GET /people` | membri attivi, in ordine di id |
| `GET /board` | vista condivisa (vedi sotto) |
| `GET /entries?from&to&person_id` | voci che toccano la finestra; default da adesso a +7 giorni, incluse le aperte |
| `POST /entries` | nuova voce del chiamante, o con `person_id` di una persona che gestisce (**403** altrimenti, anche per una persona gestita che scrive per se'); senza `start_at` inizia adesso |
| `PATCH /entries/{id}` | modifica parziale; `clear_end: true` riapre una voce; `location: ""` toglie il luogo; **403** se la voce non e' stata inserita dal chiamante |
| `DELETE /entries/{id}` | **403** se la voce non e' stata inserita dal chiamante |
| `GET /weekly-slots?person_id` | impegni fissi, per giorno e ora di inizio; filtro facoltativo per persona |
| `POST /weekly-slots` | nuovo impegno fisso, stesse regole di `POST /entries` (`person_id` solo per chi si gestisce) |
| `PATCH /weekly-slots/{id}` | modifica parziale; `clear_times: true` toglie gli orari; `location: ""` toglie il luogo; **403** se non inserito dal chiamante |
| `DELETE /weekly-slots/{id}` | **403** se non inserito dal chiamante |
| `GET /tasks?include_done` | compiti aperti in ordine di scadenza |
| `POST /tasks` | nuovo compito |
| `POST /tasks/{id}/claim` | "ci vado io"; **409** se lo ha gia' preso qualcun altro |
| `POST /tasks/{id}/unclaim` | rilascia (chiunque) |
| `POST /tasks/{id}/done` | segna fatto; se nessuno l'aveva preso lo attribuisce a chi chiude |
| `DELETE /tasks/{id}` | |
| `GET /recurring-tasks` | compiti ricorrenti, per giorno e ora |
| `POST /recurring-tasks` | nuovo compito ricorrente, un giorno per chiamata; **422** se il promemoria segue l'ora del compito. Non crea il compito del giorno: lo fa lo scheduler |
| `DELETE /recurring-tasks/{id}` | chiunque; i compiti gia' generati restano |
| `GET /push/key` | chiave pubblica VAPID; **503** se le notifiche non sono configurate |
| `POST /push/subscribe` | registra dove notificare il telefono chiamante; richiede il **token del dispositivo**, non basta `X-Person-Id` |
| `POST /push/test` | notifica di prova al solo telefono chiamante |

### La board

`GET /api/board` e' l'unica chiamata che serve alla schermata principale.
Il server calcola tutto; il client mostra.

```json
{
  "now": "2026-09-10T10:00:00Z",
  "people": [
    {
      "person": {"id": 1, "name": "Luca", "color": "#2563EB", "is_active": true},
      "status": "available",
      "current": {"id": 7, "label": "a casa, sul divano", "start_at": "...", "end_at": null, "is_available": true, ...},
      "upcoming": [ {"label": "palestra", "start_at": "...", "end_at": "..."} ]
    }
  ],
  "open_tasks": [ {"id": 3, "title": "Prendere le sorelle", "due_at": "...", "claimed_by_id": null, ...} ]
}
```

- `status`: `free` = nessuna voce in corso; `available` = voce in corso ma
  dichiarata disponibile; `busy` = voce in corso.
- `current`: se piu' voci sono in corso (una aperta di ieri, una di oggi)
  vince quella iniziata piu' di recente.
- `upcoming`: al massimo 3 voci future, in ordine di inizio.

## Migrazioni

Lo schema si cambia SOLO tramite Alembic, mai a mano sul VPS:

```bash
cd backend
# dopo aver modificato app/models.py
alembic revision --autogenerate -m "descrizione"
alembic upgrade head
```

Il test `tests/test_migrations.py` fallisce se modelli e migrazioni divergono.
Nelle migrazioni il tipo `UTCDateTime` dell'app viene reso come `sa.DateTime`
(vedi `render_item` in `alembic/env.py`), cosi' i file di migrazione non
dipendono dal codice dell'app.
