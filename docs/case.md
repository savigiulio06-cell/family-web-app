# Case di famiglia: prenotazioni e cambusa — Fase 7

Come si dice "andiamo al mare dal 3 al 10" senza telefonare a nessuno, e
come si sa se in casa c'e' la carta igienica. Il modello dati generale e' in
[modello-dati.md](modello-dati.md), l'accesso in [accesso.md](accesso.md),
le notifiche in [notifiche.md](notifiche.md). Il codice sta in
`backend/app/models.py` (tabelle), `backend/app/schemas.py` (JSON in/out),
`backend/app/routers/houses.py` (case e cambusa),
`backend/app/routers/bookings.py` (prenotazioni), `backend/app/bookings.py`
(sovrapposizioni e chi avvisare) e `backend/app/permissions.py` (chi puo'
aggiungere chi).

## In breve

- Tre case, fisse come le persone: **Casa al mare**, **Casa in collina**,
  **Casa in montagna**. La casa di citta' non c'e': e' la residenza, non si
  prenota.
- Una **prenotazione** dice chi va in quale casa da che giorno a che giorno.
  A giorni interi, non a ore. Chi ci va lo si sceglie liberamente, una o piu'
  persone.
- **Non e' esclusiva**: due prenotazioni sulla stessa casa negli stessi giorni
  convivono. Serve a sapere chi c'e', non a riservare.
- I **proprietari** (Nonno e Nonna) possono marcare una prenotazione come
  **prioritaria**. Non sposta e non cancella niente: chi ha gia' prenotato
  quei giorni riceve una notifica, e il confronto avviene a voce.
- La **cambusa** e' una checklist per casa: un prodotto, un check. Il check
  resta: chi arriva controlla che ci sia tutto, chi parte reintegra.
- Nuovo tab di primo livello **"Case"**, accanto a "Tutti" e "La mia area".

## Cosa non cambia

- `entries`, `weekly_slots`, `tasks`, la board e le loro regole: la
  prenotazione e' un dominio a parte e non genera voci sulla board.
- L'accesso via token e l'infrastruttura push: nessuna dipendenza nuova,
  nessuna chiave nuova, lo stesso `broadcast` dei compiti.

## Convenzioni di questa fase

- **Le date sono giorni.** `start_date` e `end_date` sono `Date` pure
  (`"2026-10-03"`), non datetime UTC. E' la seconda eccezione alla regola
  "il backend parla UTC", dopo gli orari del programma fisso, e per lo stesso
  motivo: un giorno di calendario non e' un istante. Un datetime al posto di
  una data e' un 422.
- **`end_date` e' incluso**: e' l'ultimo giorno di presenza, non un
  "checkout". "Dal 3 al 5" sono tre giorni. Puo' coincidere con
  `start_date` (una gita di un giorno). `end_date < start_date` e' un 422.
- **Due prenotazioni si sovrappongono** se `a.start <= b.end` e
  `b.start <= a.end`, estremi inclusi: "dal 3 al 5" e "dal 5 all'8" si toccano
  il 5. E' la condizione usata sia per le segnalazioni sia per la finestra di
  `GET /bookings`.

## Tabelle

### `houses` — le case
| campo | tipo | note |
|---|---|---|
| id | int | |
| name | str(80) | unico: "Casa al mare" |
| slug | str(40) | unico, stabile: "casa-al-mare" |

Inserite da `python -m app.seed`, come le persone: nessuna creazione
dall'app. Nell'API viaggia l'id; lo slug e' per chi ne avesse bisogno fuori
dal database.

### `people.is_house_owner` — colonna nuova
| campo | tipo | note |
|---|---|---|
| is_house_owner | bool | proprietario delle case; il seed lo mette a vero per Nonno e Nonna |

E' l'unica cosa che autorizza `bookings.is_priority`, e la decide il server.
La migrazione `2240a20a05e1` la aggiunge con default a falso sulle righe
esistenti; poi il seed, rilanciato, la alza sui nonni senza toccare altro.

### `bookings` — chi va dove e quando
| campo | tipo | note |
|---|---|---|
| id | int | |
| house_id | FK houses | |
| start_date | date | primo giorno |
| end_date | date | ultimo giorno, **incluso** |
| note | str(200)? | "portiamo il cane"; `""` in `PATCH` la toglie |
| is_priority | bool | solo se un proprietario e' tra chi crea o chi va (**403** altrimenti) |
| created_by_id | FK people | chi l'ha inserita: l'unico che puo' modificarla o cancellarla |
| created_at, updated_at | datetime | |

### `booking_participants` — chi c'e'
| campo | tipo | note |
|---|---|---|
| booking_id | FK bookings | chiave composta; cancellare la prenotazione cancella anche queste righe |
| person_id | FK people | |

Molti-a-molti, selezione libera: a volte i nonni da soli, a volte tutta la
famiglia, a volte solo mamma e papa', a volte una persona. Almeno una,
sempre; i doppioni si scartano; nell'API la lista e' `participant_ids`, in
ordine di id. Chi inserisce non deve per forza esserci (Luca prenota per i
genitori).

### `house_products` — la cambusa
| campo | tipo | note |
|---|---|---|
| id | int | |
| house_id | FK houses | una lista per casa |
| name | str(80) | "Carta igienica", "Acqua", "Pasta" |
| is_checked | bool | c'e' / manca; **resta**, non fa sparire il prodotto |
| updated_by_id | FK people? | l'ultimo che l'ha toccato |
| updated_at | datetime | |

Nessuna quantita', nessuna notifica, nessuna proprieta'. Ogni casa ha la sua
lista: in montagna serve la legna, al mare la crema solare.

## Endpoint

Tutti sotto `/api`, tutti dietro l'identita' del chiamante. Le date nelle
query e nei corpi sono `YYYY-MM-DD`.

| metodo e percorso | cosa fa |
|---|---|
| `GET /houses` | le case, in ordine di id |
| `GET /bookings?house_id&from&to` | prenotazioni che toccano i giorni `[from, to]`, di tutte le case o di una; default da oggi (ora di casa) a un anno; in ordine di inizio |
| `POST /bookings` | nuova prenotazione: `house_id`, `start_date`, `end_date`, `participant_ids` (almeno uno), `note?`, `is_priority?`; **404** casa inesistente, **403** partecipante non consentito o priorita' non consentita |
| `PATCH /bookings/{id}` | modifica parziale; `participant_ids` sostituisce la lista; `note: ""` toglie la nota; **403** se non inserita dal chiamante |
| `DELETE /bookings/{id}` | **403** se non inserita dal chiamante; nessuna notifica |
| `GET /houses/{id}/products` | la cambusa, nell'ordine in cui e' stata scritta |
| `POST /houses/{id}/products` | `{name}`; nasce non spuntato |
| `PATCH /houses/{id}/products/{pid}` | `name` e/o `is_checked`; chiunque; **404** se il prodotto non e' di quella casa |
| `DELETE /houses/{id}/products/{pid}` | chiunque |

Rispetto alla proposta iniziale (`GET /houses/{id}/bookings`) la lista delle
prenotazioni sta su `/bookings` con `house_id` facoltativo, come
`/entries?person_id`: l'elenco mostra tutte le case insieme, e il frontend
fa una fetch sola invece di una per casa.

## Permessi

Le regole stanno in `app/permissions.py`, accanto a quelle delle voci:

| azione | chi puo' |
|---|---|
| creare una prenotazione | chiunque |
| mettere una persona tra i partecipanti | chiunque, se la persona e' attiva, **Sofia e Giorgia comprese** anche per chi non le gestisce: e' l'unica eccezione a `managed_by_id`, che per voci e programma fisso resta com'e'; persona inesistente o disattivata: **403**, non un 500 |
| `is_priority = true` | solo se il chiamante o uno dei partecipanti e' proprietario (`is_house_owner`); altrimenti **403**, anche in `PATCH`. Togliere l'ultimo proprietario da una prioritaria e' un 403 finche' non si toglie anche la priorita' |
| modificare o cancellare | solo chi l'ha inserita (`created_by_id`), non chi ci va: una prenotazione di Luca "per la mamma" la corregge Luca |
| cambusa (tutto) | chiunque: e' una responsabilita' condivisa, come i compiti |

In `PATCH`, i partecipanti gia' presenti non vengono ricontrollati: una
persona disattivata nel frattempo non impedisce di correggere una data.

## La priorita' dei proprietari: segnalare, non bloccare

I nonni decidono per primi dove andare, ma l'app non sposta nessuno. Quando
una prenotazione **prioritaria** viene creata, o spostata, sopra prenotazioni
normali della stessa casa, `notify_overlaps` in `app/bookings.py` manda,
dopo il commit, una notifica push a chi ha a che fare con ciascuna
prenotazione sovrapposta: chi l'ha inserita e chi ci va. Una notifica per
prenotazione sovrapposta, cosi' il testo dice quale:

```json
{
  "title": "Prenotazione prioritaria a Casa al mare",
  "body": "Nonno e Nonna dal 8 al 12 ott: si sovrappone alla tua prenotazione dal 3 al 10 ott.",
  "url": "/#case",
  "tag": "booking-12-over-7"
}
```

Chi sta facendo l'operazione e' escluso: se la nonna mette la priorita' sopra
una prenotazione sua, non ha niente da imparare. Le persone gestite non hanno
telefoni, quindi restano fuori da sole.

**Il caso simmetrico** e' coperto: chi crea o sposta una prenotazione
**normale** sopra una prioritaria gia' esistente viene avvisato lui, insieme a
chi ci va (qui il creatore e' incluso: il messaggio e' per lui):

```json
{
  "title": "Attenzione: prenotazione prioritaria a Casa al mare",
  "body": "C'e' gia' una prenotazione prioritaria di Nonno e Nonna dal 3 al 10 ott, sovrapposta alla tua dal 8 al 12 ott.",
  "url": "/#case",
  "tag": "booking-7-under-12"
}
```

Lo stesso avviso compare anche nel frontend, sotto il form, appena salvata:
chi non ha attivato le notifiche lo vede lo stesso. Nessun blocco: la
prenotazione c'e', si mettono d'accordo.

Regole che evitano il rumore, che e' il modo piu' rapido per far spegnere le
notifiche a tutti:

- in `PATCH` si riavvisa **solo se cambiano casa, giorni o priorita'**;
  correggere la nota o aggiungere una persona non sveglia nessuno;
- lo stesso `tag` per la stessa coppia di prenotazioni: correggere due volte
  le date sostituisce la notifica invece di impilarla;
- due prioritarie sovrapposte tra loro non si avvisano;
- cancellare non avvisa: la prenotazione sparisce dal calendario e basta.

Il testo ha le date senza anno ("dal 3 al 10 ott"): e' una notifica, e una
prenotazione fatta a dicembre per agosto e' comunque "il prossimo agosto".
E' lo stesso genere di eccezione dell'ora in Europe/Rome nei promemoria
(vedi [notifiche.md](notifiche.md) §3): il payload arriva sul telefono senza
passare da nessun frontend.

Il tap sulla notifica apre `/#case`: il frontend legge l'ancora all'avvio e
atterra sulla tab "Case".

## Nel frontend

Tab **"Case"** in fondo, terzo accanto a "Tutti" e "La mia area"; board e
compiti si nascondono, tornano cambiando tab.

- **Casa** in alto, un selettore. Sotto, due sotto-tab: **Prenotazioni** e
  **Cambusa**.
- **Prenotazioni**, due viste a scelta (ricordata in
  `localStorage["famiglia.bookingsView"]`):
  - **Calendario**: una casa alla volta, griglia mensile da lunedi',
    frecce per scorrere fino a dodici mesi indietro e avanti. In ogni giorno
    un'etichetta per prenotazione con i nomi ("Nonno, Nonna", "Mamma +3"),
    col colore della prima persona e la stella se prioritaria. Sotto la
    griglia le prenotazioni del mese per esteso: e' li' che si modificano e
    cancellano, un'etichetta nel giorno e' troppo piccola.
  - **Elenco**: da oggi in poi, tutte le case insieme ("Tutte le case",
    che esiste solo qui) o una, con data, casa, persone, nota, stella.
  - Form **"Aggiungi prenotazione"**: casa, dal, al, una casella per
    persona attiva (Sofia e Giorgia comprese, per tutti), nota. La
    casella **"prioritaria"** compare solo se un proprietario e' tra me o
    chi ho spuntato: la regola e' del server, qui si evita un 403.
    Modifica e Elimina solo sulle prenotazioni inserite da me.
- **Cambusa**: la lista della casa scelta, un check per prodotto (verde
  quando c'e'), chi l'ha toccato per ultimo e quando, Rinomina (in linea) ed
  Elimina, e un campo per aggiungere. Una riga sopra spiega il verso del
  check: "spunta quello che c'e'; lascia vuoto quello che manca".
- Le prenotazioni si caricano tutte con una fetch (un anno indietro e uno
  avanti, tutte le case) e si filtrano nel client; il giro periodico dei 30
  secondi le ricarica solo mentre la tab "Case" e' aperta.
- Le date si costruiscono e si leggono in ora locale (`YYYY-MM-DD`), mai con
  `toISOString()`, che di sera darebbe il giorno UTC.

## Sul VPS

Il deploy applica la migrazione ma non lancia il seed. Dopo
`deploy/deploy.sh`, una volta:

```bash
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/python -m app.seed'
# Persone aggiunte: nessuna (gia' presenti)
# Case aggiunte: Casa al mare, Casa in collina, Casa in montagna
```

Senza, la tab "Case" mostra "Nessuna casa configurata". Il seed e'
idempotente e allinea `is_house_owner` sui nonni gia' presenti.

## Cosa coprono i test

In `backend/tests/test_houses.py`, `test_bookings.py`, `test_seed.py` e
`test_frontend.py`. Nessuna rete: l'invio e' sempre il `FakeSender` di
`conftest.py`, che ora crea anche le tre case e segna la Nonna come
proprietaria.

- Case: sono quelle del seed, la casa di citta' non c'e'; casa inesistente 404.
- Cambusa: aggiunta, spunta da chi non l'ha inserito, rinomina, rimozione da
  chiunque; il prodotto spuntato resta in lista; liste separate per casa;
  prodotto cercato sotto la casa sbagliata 404; validazioni; nessuna notifica.
- Prenotazioni: creazione, un giorno solo, validazioni (date invertite,
  casa inesistente, nessun partecipante, datetime al posto della data),
  doppioni scartati, **piu' prenotazioni sugli stessi giorni senza 409**,
  finestra di default ed esplicita con estremi inclusi, filtro per casa,
  modifica parziale, `note: ""`, 403 di chi non ha inserito, cancellazione
  che porta via anche i partecipanti.
- Permessi: chiunque aggiunge chiunque sia attivo, Sofia compresa anche da
  chi non la gestisce, anche in `PATCH`; persona inesistente o disattivata
  403 (Sofia disattivata compresa); le voci e il programma fisso di Sofia
  restano 403 per chi non la gestisce.
- Priorita': 403 senza proprietario, 201 con la nonna tra i partecipanti o
  come chiamante; in `PATCH`, togliere l'ultimo proprietario e' un 403.
- Segnalazioni: la prioritaria avvisa creatore e partecipanti delle normali
  sovrapposte con il testo e il tag attesi, escluso chi la fa, e non tocca le
  prenotazioni; non avvisa altra casa, giorni non sovrapposti o un'altra
  prioritaria; estremi inclusi; la normale sopra una prioritaria avvisa chi
  la fa e chi ci va; in `PATCH` si riavvisa solo per casa, giorni e
  priorita'; una prioritaria spostata sopra una normale avvisa; cancellare
  non avvisa; senza telefoni iscritti non si rompe niente.
- Testi: `period_text` ("il 3 ott", "dal 3 al 10 ott", "dal 28 lug al 3
  ago") e `names_text` ("Luca, Mamma e Nonna").
- Seed: i nonni sono proprietari, il flag si allinea su chi esiste gia', le
  tre case si inseriscono una volta sola.
- Frontend: la tab e i controlli della sezione sono nel documento.

Il calendario e la cambusa si provano a mano: sono l'unica parte che i test
non coprono, come per il resto del frontend.

## Fuori scope, di proposito

- Quantita' in cambusa, ricorrenza delle prenotazioni, blocco o spostamento
  automatico: decisi fuori prima di scrivere codice.
- **Voce sulla board da una prenotazione**: una prenotazione al mare
  potrebbe generare "al mare" sulla board per quei giorni. Non fatto: la
  board ragiona a ore e a "adesso", una prenotazione a giorni; e chi e' a
  mare lo scrive gia' a mano se vuole comparire. Da riconsiderare solo se
  in famiglia si nota che le due cose non tornano.
