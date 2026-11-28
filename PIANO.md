# Piano — Dashboard Famiglia

## Cos'è
PWA di coordinamento familiare: board condivisa che mostra in tempo reale chi è dove, cosa sta facendo, i propri impegni e chi è disponibile per un compito — senza dover chiamare o scriversi direttamente. Utenti: Luca, Papà, Mamma, Nonno, Nonna (5 confermati, fino a 7 potenziali), tutti su iPhone.

## Decisioni tecniche prese
- **Tipo di app**: PWA installabile su iPhone via "Aggiungi a Home" (niente app nativa)
- **Backend**: Python (FastAPI)
- **Database**: SQLite (scala ridotta, zero configurazione, backup = copia di un file)
- **Hosting**: piccolo VPS europeo a pagamento
- **Accesso**: chiave monouso per dispositivo, associata a una persona. Al primo utilizzo la chiave si "consuma" (non più riutilizzabile) e il telefono resta identificato in automatico da quel momento in poi — nessun login o PIN nell'uso quotidiano
- **Notifiche**: push reali via Web Push (richiede "Aggiungi a Home" su iOS 16.4+, service worker, chiavi VAPID) — tap sulla notifica apre direttamente l'app
- **Design**: minimale nel primo prototipo; cura estetica solo dopo aver validato l'uso reale in famiglia

## Vincoli
- Costo ricorrente: solo il VPS
- Sviluppatore singolo

## Fuori scope per ora
- Assegnazione automatica intelligente dei compiti (per ora solo vista passiva "chi è libero adesso", basata sui dati già raccolti)
- Tracciamento posizione automatico
- Integrazione "Dov'è" di Apple

## Roadmap

- [x] **Fase 0** — Consolidamento repo locale (git init, .gitignore, primo commit)
- [x] **Fase 1** — Modello dati e backend minimo (locale) — completata il 9 settembre 2026
- [x] **Fase 2** — Frontend minimale collegato (locale) — completata l'11 settembre 2026
- [x] **Fase 3** — Accesso a basso attrito (chiavi monouso per dispositivo) — completata il 12 settembre 2026
- [x] **Fase 4** — Notifiche push reali — completata il 12 settembre 2026
- [x] **Fase 5** — Infrastruttura e deploy (VPS, dominio, HTTPS) — completata il 13 settembre 2026
- [x] **Fase 6** — Test reale in famiglia — completata il 13 settembre 2026 (chiavi monouso riscattate da tutti, nonni inclusi)
- [ ] **Fase 7** — Rifinitura estetica e feature evolute
  - [x] Rifinitura estetica (griglia calendario settimanale, cura visiva) — presentata e verificata in famiglia il 13 settembre 2026
  - [x] **Gestione case** — scope deciso il 14 settembre 2026, implementata il 14 settembre 2026 (vedi "Decisioni della Fase 7 — Gestione case" e [docs/case.md](docs/case.md)):
    - 3 case prenotabili (Casa al mare, Casa in collina, Casa in montagna); la casa di città è esclusa, è la residenza
    - Prenotazione non esclusiva: più nuclei familiari possono coesistere nella stessa casa/periodo, serve solo a sapere chi c'è
    - Priorità nonni (proprietari): non è un override automatico — segnalazione + notifica push a chi ha già prenotato, senza toccare la prenotazione esistente
    - Granularità weekend → mese → semestre/anno, non oraria come le voci della board: dominio dati nuovo, non riusa `Entry`
    - Prenotazione a partecipanti multipli (selezione libera di persone, non un nucleo fisso): nonni insieme, una famiglia, solo mamma+papà, o singoli
    - Vista prenotazioni: doppia, calendario a griglia mensile e lista/agenda cronologica filtrabile per casa, a scelta dell'utente
    - Cambusa: checklist personalizzabile per casa, senza quantità numeriche, check persistente nel tempo (non sparisce se spuntato, nessuna notifica collegata)
    - Nuovo tab di primo livello "Case", allo stesso livello di "Tutti" e "Area personale"
  - [x] **Compiti ricorrenti e inserimento multiplo** — implementati il 14 settembre 2026 (vedi "Decisioni della Fase 7 — Compiti ricorrenti e inserimento multiplo")
  - [ ] Compito "imperativo" diretto a una persona (dopo gestione case)
  - [ ] Calendario: vista mensile degli impegni, come nuova sezione

## Decisioni della Fase 1 (9 settembre 2026)
- **Persistenza**: SQLAlchemy 2.0 + Alembic sopra SQLite. Lo schema cambia solo tramite migrazioni; un test fallisce se modelli e migrazioni divergono.
- **Voce di stato/impegno**: un solo campo testo "luogo/attività" + flag "disponibile comunque". Fine opzionale (voce aperta). Lo stato in corso/futura/passata si calcola, non si salva.
- **Identità anticipata dalla Fase 3**: tabella `devices` già creata (vuota); la persona corrente arriva da un'unica dependency (`get_current_person`), in sviluppo via header `X-Person-Id`, rifiutato in produzione. In Fase 3 si sostituisce solo quella funzione.
- **Compiti**: solo una tantum; ricorrenza rimandata a dopo il test in famiglia. Il claim risponde 409 se qualcun altro l'ha già preso.
- **Board**: un solo endpoint `GET /api/board` calcolato dal server (stato, voce in corso, prossime 3, compiti aperti). Il frontend della Fase 2 è quasi solo presentazione.
- **Tempo**: tutto in UTC nel backend; conversione a Europe/Rome nel client.
- **Convenzioni**: identificatori in inglese nel codice, testi utente in italiano.
- Dettaglio completo in [docs/modello-dati.md](docs/modello-dati.md).

## Decisioni della Fase 2 (11 settembre 2026)
- **Niente framework né build step**: `frontend/` è HTML + CSS + JS statici. Una dipendenza in meno da mantenere, e il codice resta leggibile senza toolchain.
- **Servito da FastAPI**: `StaticFiles` montato su `/` in `app/main.py`, come ultima route perché è un catch-all. Stessa origine per pagina e API → niente CORS da configurare, e l'assetto coincide con quello del VPS (Fase 5). Un test dedicato verifica che il mount non oscuri `/api/*`.
- **Una pagina sola**: `GET /api/board` alimenta tutto (persone, stato, voce in corso, prossime, compiti). Il client presenta, non calcola.
- **Compiti in sola lettura** in Fase 2: claim e "fatto" sono arrivati con le notifiche in Fase 4, quando il flusso ha avuto senso.
- **Tempo**: conversione UTC ↔ Europe/Rome tutta nel client, con fuso esplicito. I `datetime-local` sono naive e vanno convertiti con `toISOString()` prima dell'invio, altrimenti il backend risponde 422.
- **Aggiornamento a polling** (30 s + rientro sulla scheda): sufficiente per cinque persone, niente WebSocket finché non si dimostra necessario.
- **Identità**: selettore "Sei:" salvato nel browser, che riempie l'header `X-Person-Id`. È il segnaposto della Fase 1 e sparisce in Fase 3.

## Decisioni della Fase 3 (12 settembre 2026)
- **Chiave monouso generata da uno script**, non da un endpoint: `python -m app.devices new --person Nonna`. Stampata una volta sola, consegnata a mano. Nessuna scadenza: l'unico annullamento è la revoca.
- **Token persistente per dispositivo**, restituito dal riscatto e salvato in `localStorage`, inviato come `Authorization: Bearer`. Scartato il cookie `HttpOnly` perché `Secure` impedirebbe le prove in LAN senza HTTPS, con due comportamenti da tenere allineati.
- **Sul server solo hash SHA-256** di chiave e token: sono segreti casuali, non password, e servono ricerche per hash con indice unico. Nessuna dipendenza nuova.
- **Riscatti simultanei**: vince chi aggiorna la riga con `consumed_at IS NULL` nella WHERE; l'altro riceve 409. Un test con due thread e database su file lo verifica.
- **`X-Person-Id` resta solo fuori produzione**; in produzione vale solo il token e il 503 della Fase 1 diventa 401. La disattivazione definitiva si verifica in Fase 5.
- **Manifest anticipato qui**: senza `display: standalone` l'icona sulla Home è un segnalibro Safari e il token non avrebbe un contenitore suo. Serve comunque in Fase 4.
- **Il selettore "Sei:" sparisce**: l'identità arriva dal token, resta un'etichetta col nome.
- Dettaglio completo in [docs/accesso.md](docs/accesso.md).

## Decisioni della Fase 4 (12 settembre 2026)
- **Chiavi VAPID generate da uno script**, `python -m app.push keys`, e salvate solo nel `.env`: nessun file `.pem` da custodire sul VPS. Senza chiavi le notifiche sono spente e il resto dell'app funziona identico (503 sugli endpoint push).
- **La sottoscrizione appartiene al dispositivo**, non alla persona: la revoca della Fase 3 spegne anche le notifiche senza codice in piu', e chi ha due telefoni riceve su entrambi. Gli endpoint push chiedono il token, con `X-Person-Id` rispondono 401.
- **Scheduler dentro il processo FastAPI** (APScheduler, un giro ogni 30 s), non cron: una cosa in meno da configurare in Fase 5. Non parte in ambiente di test ne' senza chiavi.
- **`reminded_at` significa "promemoria gestito", non "notifica spedita"**: il compito si marca con lo stesso compare-and-set del riscatto della chiave, poi si decide se inviare. Due casi si chiudono senza notificare nessuno: compito gia' preso in carico (la domanda ha gia' risposta) e scadenza gia' passata (il server e' stato fermo).
- **Al massimo una volta**: si marca prima di inviare, quindi un push service irraggiungibile fa perdere il promemoria invece di rimandarlo a ogni giro. Una notifica che arriva cinque volte e' peggio di una che non arriva.
- **Il testo della notifica ha l'ora in Europe/Rome**: unica eccezione alla regola "il backend parla UTC", perche' il payload arriva sul telefono senza passare da nessun frontend.
- **Service worker senza cache offline**: serve solo a mostrare la notifica e a gestire il tap. La cache e' la causa numero uno di "ho aggiornato ma vedo la versione vecchia"; semmai in Fase 7.
- **Push non provate su iPhone**: richiedono HTTPS, quindi la prova vera e' in Fase 5. Qui sono coperte da test con invio finto e provabili dal desktop su `localhost`.
- Dettaglio completo in [docs/notifiche.md](docs/notifiche.md).

## Decisioni della Fase 5 (13 settembre 2026)
- **Piccolo VPS europeo**, dominio `famiglia.example.org`, HTTPS via Caddy/Let's Encrypt, firewall ufw solo su 22/80/443, backup notturno con timer systemd. Dettaglio completo in [docs/deploy.md](docs/deploy.md).
- **Permesso delegato**: Sofia e Giorgia sono persone sulla board ma non utenti della piattaforma — solo la mamma inserisce/modifica le loro voci (`Person.managed_by_id`).
- **Campo `luogo`** separato dall'attività su ogni voce.
- Sito verificato in produzione da remoto (health, board, auth-by-token, `/openapi.json` disattivato).

## Decisioni della Fase 6 (13 settembre 2026)
- Chiave monouso reale generata e riscattata da ogni familiare, nonni inclusi: "Aggiunta a Home", token persistente, notifiche attive. Nessun problema di accesso segnalato.
- Presentazione fatta in famiglia con richiesta di feedback su impaginazione e usabilità per ciascuno, in attesa di risposta.

## Decisioni della Fase 7 — Gestione case (14 settembre 2026)
- **Dominio nuovo, a giorni**: tabelle `houses`, `bookings`, `booking_participants`, `house_products` e colonna `people.is_house_owner`, migrazione `2240a20a05e1`. Le date delle prenotazioni sono `Date` pure (`start_date`, `end_date` incluso), non istanti UTC: si prenota "dal 3 al 10", non un'ora. Nessun riuso di `entries`.
- **Case dal seed**, come le persone: Casa al mare, Casa in collina, Casa in montagna. La casa di città non c'è. `python -m app.seed` va **rilanciato sul VPS dopo il deploy** (il deploy non lo fa): inserisce le case e mette `is_house_owner` a Nonno e Nonna sulle righe già esistenti.
- **Partecipanti liberi** (many-to-many, almeno uno): chiunque aggiunge chiunque sia attivo; Sofia e Giorgia solo chi le gestisce (`check_can_add_participant` in `app/permissions.py`, accanto alle regole delle voci). Modifica e cancellazione solo di chi ha inserito (`created_by_id`).
- **Non esclusiva**: nessun 409, mai. La priorità (`is_priority`) è accettata solo se un proprietario è tra il chiamante o i partecipanti, 403 altrimenti; togliere l'ultimo proprietario da una prioritaria è un 403 finché non si toglie anche la priorità.
- **Segnalazione, non override** (`app/bookings.py`, dopo il commit, stesso `broadcast` dei compiti): una prioritaria creata o spostata sopra prenotazioni normali avvisa creatore e partecipanti di ciascuna, con una notifica per prenotazione sovrapposta, escluso chi sta facendo l'operazione. Caso simmetrico incluso: una normale creata o spostata sopra una prioritaria avvisa chi l'ha appena fatta e chi ci va, e il frontend mostra lo stesso avviso sotto il form. In `PATCH` si riavvisa solo se cambiano casa, giorni o priorità; nota e partecipanti no. Cancellare non avvisa. Tag stabile per coppia di prenotazioni, così una correzione sostituisce la notifica invece di impilarla. Il tap apre `/#case`, che atterra sulla tab.
- **Endpoint**: `GET /api/houses`; `GET /api/bookings?house_id&from&to` (finestra di date, default da oggi a un anno, tutte le case o una: una fetch sola per il frontend, invece di una per casa come nella proposta iniziale), `POST /api/bookings`, `PATCH|DELETE /api/bookings/{id}`; cambusa annidata sotto la casa: `GET|POST /api/houses/{id}/products`, `PATCH|DELETE /api/houses/{id}/products/{pid}`.
- **Cambusa con la fiducia dei compiti**: chiunque aggiunge, rinomina, spunta e toglie; `updated_by_id`/`updated_at` dicono chi è stato l'ultimo. Nessuna notifica, nessuna quantità, il check resta.
- **Frontend**: terzo tab "Case" (board e compiti si nascondono). Selettore casa in alto, sotto-tab Prenotazioni/Cambusa; vista calendario (una casa, griglia mensile ±12 mesi, etichette con i nomi e ★ per la priorità, elenco del mese sotto la griglia per modificare) o elenco (tutte le case o una, da oggi in poi), scelta ricordata in `localStorage`. La casella "prioritaria" compare solo se un proprietario è tra me o chi va. Le prenotazioni si caricano tutte (un anno indietro e uno avanti) con una fetch e si filtrano nel client; il giro periodico le aggiorna solo nella tab "Case".
- Dettaglio completo in [docs/case.md](docs/case.md).

## Decisioni della Fase 7 — Compiti ricorrenti e inserimento multiplo (14 settembre 2026)
- **Inserimento multiplo solo nel frontend**: "Per chi" diventa una scelta multipla (solo per chi gestisce qualcuno) nelle attività e nel programma fisso, e il programma fisso accetta più giorni. Il client manda una POST per persona e per giorno: nessuna riga condivisa, nessuna modifica al backend, ogni chiamata passa da `check_can_create_for`. La modifica resta di una persona e un giorno.
- **Compito ricorrente = modello + generazione**: tabella `recurring_tasks` (una riga per giorno, `due_time`/`remind_time` ore locali come `weekly_slots`) e `tasks.recurring_task_id`, migrazione `8186c1da5ba1`. Lo scheduler genera un `Task` normale nel giorno di casa giusto (`generate_recurring_tasks` in `app/reminders.py`, nello stesso giro e prima dei promemoria).
- **Idempotenza con `last_generated_on`**: il giorno di casa dell'ultima generazione, scritto con compare-and-set nella stessa transazione del compito. Un riavvio o due giri non duplicano.
- **Nessuna notifica nuova**: alla generazione parte solo "Nuovo compito", identica a quella di un compito creato a mano (`new_task_notification`); claim e promemoria restano quelli di sempre.
- **Meglio niente che in ritardo**: se l'ora del compito è già passata non si genera (stesso criterio dei promemoria) e il compito torna la settimana dopo. **Mai prima delle 7:00**, per non svegliare tutti a mezzanotte, salvo i compiti che scadono prima delle 7, generati da mezzanotte.
- **Fiducia familiare**: chiunque crea e cancella un compito ricorrente. Cancellare ferma le generazioni future; i compiti già generati restano (`ON DELETE SET NULL`). Nessuna modifica: si cancella e si ricrea. Endpoint `GET|POST /api/recurring-tasks`, `DELETE /api/recurring-tasks/{id}`.
- **Frontend**: nel form "Aggiungi compito" la casella "Si ripete ogni settimana" sostituisce data e ora con i giorni e un orario; una POST per giorno, nessun compito creato dal client (lo genera il server). L'elenco dei ricorrenti, con "Elimina", sta sotto il form in "Tutti".
- Dettaglio in [docs/modello-dati.md](docs/modello-dati.md) e [docs/notifiche.md](docs/notifiche.md) §3ter.

## Note
- Questo file va aggiornato (checkbox spuntate, nuove decisioni annotate) man mano che si avanza