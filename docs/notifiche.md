# Notifiche push — Fase 4

Come parte il promemoria di un compito e come arriva sui telefoni di casa.
Il modello dati e' in `docs/modello-dati.md`, l'accesso in `docs/accesso.md`.
Il codice sta in `backend/app/push.py` (invio e chiavi),
`backend/app/reminders.py` (chi avvisare e quando), `backend/app/scheduler.py`
(il giro periodico), `backend/app/routers/push.py` (endpoint) e
`frontend/sw.js` (il service worker che mostra la notifica).

## In breve

- Il server ha una coppia di chiavi **VAPID** che lo identifica verso Apple e
  Google. Si generano una volta con `python -m app.push keys` e vivono solo
  nel `.env`.
- Ogni telefono, dall'app installata, chiede il permesso e si **sottoscrive**:
  il server salva dove trovarlo in `push_subscriptions`.
- Quando un compito ha `remind_at` e quel momento arriva, uno **scheduler
  interno** al processo FastAPI manda la notifica a tutti i telefoni attivi:
  "Andare a prendere le sorelle — entro le 20:00". Se qualcuno se n'e' gia'
  preso carico, il promemoria arriva solo a lui.
- Anche le **azioni sui compiti** avvisano tutti, subito: un compito nuovo,
  un "Ci vado io", un "Fatto" (vedi §3bis).
- I **compiti ricorrenti** fanno nascere il compito del giorno dallo stesso
  scheduler, con la stessa notifica "Nuovo compito" e nessuna in piu' (§3ter).
- Chi tocca la notifica apre l'app e trova il bottone **"Ci vado io"**.
- Senza chiavi VAPID configurate non parte niente e non si rompe niente: gli
  endpoint push rispondono 503 e il resto dell'app funziona identico.

## Cosa non cambia

- Gli endpoint `claim`, `unclaim` e `done`: esistono dalla Fase 1, sono gli
  stessi, e da questa fase hanno finalmente dei bottoni.
- `entries`, la board, l'accesso via token della Fase 3.
- Il resto del backend continua a parlare solo UTC. L'unica eccezione e' il
  testo della notifica (vedi §3).

## 1. Chiavi VAPID

Una coppia di chiavi ECDSA P-256 che dice al push service "questo messaggio
viene dal server della famiglia". La pubblica finisce anche nel browser (e'
l'`applicationServerKey`), la privata firma ogni invio e non esce mai dal
server.

```bash
python -m app.push keys --subject mailto:admin@example.org
# VAPID_PUBLIC_KEY=B...   (87 caratteri)
# VAPID_PRIVATE_KEY=...  (43 caratteri)
# VAPID_SUBJECT=mailto:admin@example.org
```

Le tre righe si incollano nel `.env`, che non e' nel repository. Niente file
`.pem` da custodire sul VPS: la privata e' il valore grezzo a 32 byte in
base64url, la forma che `pywebpush` accetta come stringa.

**Le chiavi sono stabili.** Cambiarle invalida tutte le sottoscrizioni
esistenti: ogni telefono dovrebbe riattivare le notifiche dall'app. Si
rigenerano solo se la privata viene compromessa.

**Senza chiavi** (`push_enabled` falso, cioe' una delle tre vuota) lo
scheduler non parte nemmeno, e `/api/push/*` risponde **503 "Notifiche non
configurate su questo server."**. E' lo stato di una macchina appena clonata,
e deve restare uno stato normale, non un guasto.

## 2. Sottoscrizione: dove sta un telefono

| metodo e percorso | cosa fa |
|---|---|
| `GET /api/push/key` | la chiave pubblica, che il browser usa come `applicationServerKey` |
| `POST /api/push/subscribe` | registra dove mandare le notifiche a questo telefono |
| `POST /api/push/test` | manda subito una notifica di prova al solo telefono che chiama |

Il corpo di `subscribe` e' esattamente quello che il browser produce con
`subscription.toJSON()`, cosi' il frontend lo inoltra senza rimaneggiarlo:

```json
{
  "endpoint": "https://web.push.apple.com/QDm...",
  "keys": {"p256dh": "BFx...", "auth": "k9s..."}
}
```

**`subscribe` e `test` chiedono il dispositivo, non la persona.** Usano
`CurrentDevice` (`app/auth.py`), che accetta solo `Authorization: Bearer`:
dietro `X-Person-Id` non c'e' nessun telefono a cui legare una sottoscrizione,
quindi lo sviluppo da curl riceve **401** con un messaggio che lo dice.
`GET /key` si accontenta della persona — la chiave pubblica finisce comunque
in ogni browser — ma resta dietro l'identita' come tutto il resto di `/api`:
l'unica eccezione in tutta l'applicazione e' il riscatto della chiave.

**Una riga per telefono.** `subscribe` cancella prima le righe con lo stesso
`device_id` *o* lo stesso `endpoint`, poi inserisce. Copre i due casi veri: lo
stesso telefono che rifa' la procedura (endpoint nuovo, device vecchio) e la
stessa installazione che riscatta una chiave nuova (endpoint vecchio, device
nuovo). Chiamarlo dieci volte lascia sempre una riga sola.

**La sottoscrizione e' del dispositivo, non della persona**, e questa e' la
decisione che fa risparmiare piu' codice: la revoca della Fase 3 spegne anche
le notifiche senza una riga in piu', perche' i destinatari si cercano
scartando i dispositivi con `revoked_at`. Chi ha due telefoni riceve su
entrambi.

**`POST /api/push/test`** serve alla Fase 5, sul VPS: e' la differenza tra
provare le notifiche in tre secondi e creare un compito con il promemoria fra
un minuto. Se il push service rifiuta, il motivo torna nella risposta (**502**)
invece di restare nei log del server, cosi' si legge dal telefono che si sta
provando.

## 3. Il promemoria: quando parte e quando no

`run_due_reminders(db, now, send)` in `app/reminders.py`. Prende i compiti con
`remind_at` passato, non ancora trattati e non ancora fatti, e per ciascuno:

1. **se lo prende**, con lo stesso compare-and-set del riscatto della chiave
   (`docs/accesso.md` §2): `UPDATE tasks SET reminded_at = now WHERE id = ?
   AND reminded_at IS NULL`, e va avanti solo se ha aggiornato una riga. Cosi'
   il promemoria parte una volta sola anche se un domani il VPS girasse con
   piu' worker, dove due processi vedrebbero lo stesso compito scaduto;
2. **decide a chi mandarlo**. Due casi non fanno partire il broadcast:
   - **la scadenza e' gia' passata**: il server e' stato fermo (deploy, reboot)
     e il momento e' passato. Una notifica in ritardo e' peggio di nessuna
     notifica, e non parte niente, nemmeno a chi l'aveva preso in carico;
   - **il compito e' gia' preso in carico**: la domanda "chi ci va?" ha gia'
     risposta, e svegliare cinque telefoni per confermarla e' solo rumore. Il
     rumore e' il modo piu' rapido per far disattivare le notifiche a tutti.
     Ma chi se n'e' preso carico il promemoria lo vuole — e' lui che deve
     ricordarsi di andare — quindi lo stesso payload va **solo ai suoi
     telefoni** (`subscriptions_for_person`), nessun altro;
3. altrimenti **manda a tutti i telefoni attivi**: dispositivo non revocato,
   persona attiva. Nessuna esclusione di chi ha creato il compito — chi scrive
   "chi prende le sorelle alle 20?" alle tre del pomeriggio vuole il
   promemoria anche per se'.

**`reminded_at` significa "promemoria gestito", non "notifica spedita a
tutti".** Nei due casi del punto 2 viene valorizzato lo stesso, ed e' proprio
quello che impedisce di riconsiderare il compito a ogni giro dello scheduler.
Entrambi lasciano una riga di log `INFO` che dice quale dei due e' stato, cosi'
un "perche' non e' arrivata?" si risolve leggendo i log invece che
indovinando.

**Marcare prima di inviare** vuol dire "al massimo una volta": se il push
service e' irraggiungibile, il promemoria si perde invece di ripartire a ogni
giro. Per una notifica come "chi va a prendere le sorelle?" e' il verso giusto
dell'errore — una che arriva cinque volte e' peggio di una che non arriva.

**Il testo**:

```json
{
  "title": "Andare a prendere le sorelle",
  "body": "entro le 20:00 - tocca per prenderlo in carico",
  "url": "/",
  "tag": "task-7"
}
```

Lo stesso `tag` fa si' che due notifiche dello stesso compito si sostituiscano
invece di impilarsi sulla schermata di blocco. L'ora nel corpo e' `due_at`
convertito in **Europe/Rome**: e' l'unico punto del backend che formatta un
orario per una persona invece di lasciarlo in UTC al client, perche' il
payload di una push arriva sul telefono senza passare da nessun frontend. E'
un'eccezione consapevole alla convenzione della Fase 1, non una dimenticanza.

`broadcast(db, payload, send, now, subscriptions=None)` manda a una lista di
sottoscrizioni, e senza lista a tutte quelle attive: e' la stessa funzione per
il promemoria a tutti, per quello al solo incaricato e per le notifiche del
router dei compiti (§3bis).

**Errori di consegna**, in `broadcast`:

| risposta del push service | cosa succede |
|---|---|
| 404 o 410 | il browser ha buttato la sottoscrizione: la riga viene **cancellata**, non ritentata |
| qualunque altro errore, o nessuna risposta | log `WARNING`, la riga resta, quella notifica e' persa |
| consegnata | si aggiorna `last_sent_at` |

## 3bis. Le notifiche delle azioni sui compiti

Oltre al promemoria dello scheduler, `app/routers/tasks.py` manda un
broadcast a tutti i telefoni attivi in tre momenti, sempre **dopo il commit**
(se l'invio fallisse, il compito e' comunque salvato):

| azione | `title` | `body` | `tag` |
|---|---|---|---|
| `POST /api/tasks` | `Nuovo compito` | `<titolo> — entro le 20:00` | `task-<id>-new` |
| `POST /api/tasks/{id}/claim`, solo al primo claim | `<titolo>` | `se ne occupa Mamma` | `task-<id>-claim` |
| `POST /api/tasks/{id}/done`, solo alla prima chiusura | `<titolo>` | `fatto da Mamma` | `task-<id>-done` |

Ripetere un claim (stessa persona), ricevere un 409, rilasciare con `unclaim`
o chiudere due volte non manda niente. Il nome in "fatto da" e' quello di
`claimed_by`, che a quel punto e' sempre valorizzato: o lo era gia', o e'
appena stato attribuito a chi chiude.

I tag sono diversi da quello del promemoria (`task-<id>`) di proposito: sono
eventi distinti dello stesso compito e non devono sostituirsi a vicenda sulla
schermata di blocco. Il router riceve il `Sender` come dependency
(`get_sender`), quindi nei test e' lo stesso `FakeSender` dei promemoria.

## 3ter. I compiti ricorrenti

`generate_recurring_tasks(db, now, send)` in `app/reminders.py`, chiamata
dallo scheduler a ogni giro **prima** di `run_due_reminders`, nella stessa
sessione. Crea il compito del giorno dai modelli di `recurring_tasks`
(`docs/modello-dati.md`), e **l'unica notifica che manda e' "Nuovo
compito"**, costruita dalla stessa `new_task_notification` di `POST
/api/tasks`: stesso titolo, stesso testo, stesso tag `task-<id>-new`. Claim,
"fatto" e promemoria del compito generato seguono §3 e §3bis, senza nessun
tipo di notifica nuovo.

Quando **non** parte niente:

- **prima delle 7:00**, ora di casa: il modello aspetta, altrimenti la
  notifica sveglierebbe tutti a mezzanotte. Un compito che scade prima delle 7
  si genera invece da mezzanotte, perche' alle 7 sarebbe gia' scaduto e non
  comparirebbe mai;
- **l'ora del compito e' gia' passata**: stesso criterio del promemoria, una
  notifica per un compito gia' scaduto e' peggio di niente. Il modello si marca
  lo stesso e il compito torna la settimana dopo;
- **gia' generato oggi**: `last_generated_on` e' il giorno di casa
  dell'ultima generazione, scritto con un compare-and-set nella stessa
  transazione del compito. Un riavvio o un secondo giro non duplicano niente.

Creare un modello non crea il compito e non manda niente: se il giorno e' oggi
e l'ora non e' passata, il compito arriva al giro dopo, entro 30 secondi.

## 4. Lo scheduler

`app/scheduler.py`: un `BackgroundScheduler` di APScheduler dentro il processo
FastAPI, avviato e fermato dal `lifespan` di `app/main.py`. Niente cron
esterno: una cosa in meno da configurare sul VPS e da ricordare in Fase 5.

Un giro **ogni 30 secondi**, quindi il promemoria parte entro mezzo minuto
dall'ora prevista — per "alle 20:00 chiedete chi va" e' piu' che sufficiente, e
costa una `SELECT` indicizzata. `coalesce=True` perche' dopo una pausa non
recuperi i giri persi uno a uno, `max_instances=1` perche' due giri non si
sovrappongano mai sullo stesso database.

I log dell'applicazione escono davvero: `configure_logging()` in
`app/main.py` mette un handler sulla radice, perche' uvicorn configura solo i
propri logger e senza quella riga tutto cio' che `app.*` scrive sotto WARNING
sparirebbe — incluse le spiegazioni del §3.

**Quando non parte**, e non e' un errore:

- **senza chiavi VAPID**: non ci sarebbe niente con cui firmare;
- **con `APP_ENV=test`**: il `lifespan` gira anche sotto `TestClient`, e un
  thread che scrive sul database di sviluppo mentre la suite gira sarebbe una
  sorpresa spiacevole. Le `dependency_overrides` non raggiungono il lifespan
  (non e' una richiesta), quindi la guardia legge le impostazioni vere e una
  fixture autouse in `conftest.py` mette `APP_ENV=test` nell'ambiente prima di
  qualunque test.

## 5. Il service worker

`frontend/sw.js`, servito dalla stessa `StaticFiles` del resto, quindi con
scope `/`. Fa due cose sole:

- **`push`**: legge il JSON e chiama `showNotification`. Se il payload manca o
  e' illeggibile mostra un testo di riserva — su iOS una push ricevuta senza
  mostrare niente puo' far revocare il permesso all'app;
- **`notificationclick`**: chiude la notifica e porta davanti la finestra
  dell'app se e' gia' aperta, altrimenti ne apre una su `/`.

**Nessuna cache offline, di proposito.** Non serve a questa fase, ed e' la
causa numero uno di "ho aggiornato ma vedo la versione vecchia". Semmai in
Fase 7.

## 6. Nel frontend

**Bottoni sui compiti** (`renderTasks` in `app.js`): "Ci vado io" se nessuno
l'ha preso, "Non ci vado piu'" se l'ho preso io, "Fatto" sempre. Dopo ogni
azione la board si ricarica; un **409** ("se n'e' gia' preso carico qualcun
altro") non e' un guasto, si mostra il messaggio del server e si ricarica,
cosi' si vede subito chi l'ha preso.

**Form "Nuovo compito"**: titolo, scadenza e promemoria facoltativo. Senza di
questo i compiti si sarebbero potuti creare solo da `/docs`, e la fase non
sarebbe provabile in famiglia. La regola "il promemoria precede la scadenza"
resta solo nel backend, che risponde 422: il suo messaggio finisce nella riga
di errore, e la regola sta in un posto solo.

**Attivazione delle notifiche**: un bottone "Attiva le notifiche" nella
toolbar, che compare solo se le push sono possibili e il permesso non e'
ancora stato dato o negato. Al tap chiede il permesso, registra il service
worker, si sottoscrive e manda tutto a `/api/push/subscribe`. Poi restano
"Notifiche attive" e un bottone "Prova".

Deve partire **da un gesto dell'utente**: su iOS `Notification.requestPermission()`
chiamata da sola viene rifiutata senza nemmeno mostrare il prompt. All'avvio,
se il permesso c'e' gia', la sottoscrizione si riallinea in silenzio.

## 7. Percorso completo

1. Una volta per server: `python -m app.push keys`, tre righe nel `.env`,
   riavvio.
2. Su ogni telefono, dall'app installata: "Attiva le notifiche", si accetta il
   permesso di iOS. (Facoltativo: "Prova", per vedere che arrivi.)
3. Chiunque crea il compito: "Andare a prendere le sorelle", entro le 20:00,
   promemoria alle 19:30.
4. Alle 19:30 tutti i telefoni suonano — o solo quello di chi se n'e' gia'
   preso carico.
5. Chi puo' tocca la notifica, l'app si apre sulla board, tocca "Ci vado io".
6. Fatto il giro, tocca "Fatto" e il compito sparisce dalla board.

## 8. Cosa coprono i test

In `backend/tests/test_push.py`, `test_reminders.py` e `test_scheduler.py`.
**Nessuno esce in rete**: l'invio e' sempre il `FakeSender` di `conftest.py`,
e il tempo e' sempre l'orologio finto — nessuno `sleep`.

- Sottoscrizione: serve il token del dispositivo (401 con `X-Person-Id`);
  risottoscriversi non lascia doppioni, in nessuno dei due versi; un
  dispositivo revocato non si sottoscrive; senza chiavi VAPID tutto 503.
- Prova: arriva solo al telefono che la chiede, aggiorna `last_sent_at`, 404
  senza sottoscrizione, 502 con il motivo vero del push service, e una
  sottoscrizione morta viene cancellata.
- Promemoria: futuro non parte; scaduto va a tutti i telefoni attivi, creatore
  compreso; il secondo giro non rimanda niente (e' la protezione dai riavvii);
  il testo e' quello atteso, con l'ora in Europe/Rome.
- **Le due condizioni senza broadcast**: compito gia' preso in carico (arriva
  solo ai telefoni di chi l'ha preso, anche se ne ha due, e a nessun altro) e
  scadenza passata (non parte niente, nemmeno all'incaricato). In entrambi i
  casi si verifica anche che `reminded_at` sia valorizzato e che il giro
  successivo non faccia niente. Un compito preso e poi rilasciato prima del
  promemoria invece notifica tutti.
- Azioni sui compiti (`test_tasks.py`): nuovo compito, claim e fatto avvisano
  tutti i telefoni con il testo e il tag attesi; claim ripetuto, 409, unclaim
  e doppio "fatto" non mandano niente; senza telefoni iscritti non si rompe
  niente.
- Compiti ricorrenti (`test_recurring_tasks.py`): il giorno giusto genera
  con le ore di casa convertite in UTC; due giri nello stesso giorno non
  duplicano; un giorno sbagliato non genera; la notifica "Nuovo compito" parte
  una volta sola ed e' identica a quella di un compito creato a mano, e il
  promemoria resta alla sua ora. Poi i casi di confine: ora gia' passata (niente,
  e il compito torna la settimana dopo), niente prima delle 7 (e da mezzanotte
  per un compito che scade prima), giorno di casa e non UTC, ora solare. Il
  router: creazione senza notifiche, validazioni, ordine, chiunque crea e
  cancella, i compiti generati sopravvivono al modello.
- Destinatari: dispositivo revocato e persona disattivata sono esclusi.
- Consegna: 410 cancella la riga, un errore temporaneo la lascia e il
  promemoria resta marcato lo stesso (al massimo una volta).
- L'adattatore verso `pywebpush`: quali argomenti riceve, che ogni invio abbia
  claims suoi (la libreria ci scrive dentro `aud` e non lo ripulisce: un
  dizionario riusato firmerebbe la seconda notifica per il destinatario della
  prima), e che 404/410 diventino `PushGone` e tutto il resto `PushFailed`.
- Scheduler: non parte in ambiente di test, non parte senza chiavi, e con le
  chiavi registra un giro da 30 secondi che non si sovrappone a se stesso.

## 9. Limiti di iOS, e cosa resta da provare in Fase 5

Le push su iPhone funzionano solo se:

- l'app e' stata **aggiunta alla schermata Home** (il manifest con
  `display: standalone` c'e' dalla Fase 3) e iOS e' almeno 16.4;
- il permesso e' stato chiesto **da un tap**;
- la pagina e' servita da un **contesto sicuro**, cioe' HTTPS (oppure
  `localhost`). Su `http://192.168.x.x` dal telefono `navigator.serviceWorker`
  non esiste proprio: il bottone non compare e tutto il resto dell'app
  funziona identico. E' lo stato normale finche' non arriva la Fase 5.

Quindi **in questa fase le push non sono state provate su un iPhone vero**: e'
coperto dai test con invio finto, e il giro completo si puo' provare dal
desktop su `http://localhost:8000`, che e' un contesto sicuro. Da verificare
a mano in Fase 5, sul VPS con HTTPS: il permesso su iOS, l'arrivo della
notifica a schermo bloccato con `POST /api/push/test`, e il tap che apre l'app
sulla board.
