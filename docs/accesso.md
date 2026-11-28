# Accesso a basso attrito — Fase 3

Come un telefono di famiglia entra nell'app e resta riconosciuto. Riferimento
per le notifiche (Fase 4) e il deploy (Fase 5). Il modello dati e' in
`docs/modello-dati.md`: i campi usati qui sono tutti nella tabella `devices`
creata in Fase 1, quindi **nessuna migrazione**. Il codice sta in
`backend/app/security.py` (segreti), `backend/app/auth.py` (identita'),
`backend/app/routers/auth.py` (riscatto), `backend/app/devices.py` (script).

## In breve

- Ogni telefono riceve una **chiave monouso** generata da Luca con uno
  script (`python -m app.devices new`) e consegnata a mano.
- La chiave si inserisce una volta sola in una pagina dell'app; il server la
  consuma e restituisce un **token persistente** del dispositivo.
- Il token resta salvato sul telefono e viaggia in ogni chiamata
  (`Authorization: Bearer ...`); `get_current_person` lo traduce nella
  persona. Nessun login, PIN o password nell'uso quotidiano.
- Un telefono perso si spegne con `python -m app.devices revoke <id>`: dalla
  richiesta successiva riceve 401 e torna alla pagina della chiave.

## Cosa non cambia

- `entries`, `tasks`, la board e la regola "modifico solo le mie voci".
- `X-Person-Id` in sviluppo e nei test: continua a funzionare identico quando
  `APP_ENV` non e' `production`. La sua disattivazione definitiva si verifica
  insieme in Fase 5.
- Gli endpoint esistenti: dipendono tutti da `get_current_person`, che cambia
  dentro ma non nella firma.

## Lessico

| termine | cos'e' | quanto vive |
|---|---|---|
| chiave (key) | segreto monouso, 16 simboli, consegnato a mano | dal `new` al primo accesso |
| token | segreto persistente del dispositivo, generato dal server al riscatto | finche' il dispositivo non e' revocato o l'app non e' disinstallata |
| dispositivo (device) | una riga di `devices`; una persona puo' averne piu' d'uno (iPhone e iPad) | |

Sul server si salvano solo gli hash SHA-256 (`key_hash`, `token_hash`): un
dump del database non permette di impersonare nessuno. Basta SHA-256 semplice,
non bcrypt o argon2, perche' chiave e token sono segreti casuali ad alta
entropia, non password scelte da persone, e la ricerca per hash con indice
unico richiede un hash deterministico. Nessuna dipendenza nuova.

## 1. Generare e consegnare una chiave

Script `backend/app/devices.py`, stesso spirito di `app.seed`: si lancia da
`backend/`, usa `SessionLocal`, non e' un endpoint. Sul VPS si lancia via SSH
(Fase 5).

```bash
python -m app.devices new --person Nonna --label "iPhone di Nonna"
# Dispositivo #3 per Nonna (iPhone di Nonna). Chiave:
#
#     K7PM-3RWX-9HQD-T2FZ
#
# Va inserita una volta sola nell'app, aperta dall'icona sulla schermata Home.
# Non e' salvata in chiaro: se si perde, revoca il dispositivo e generane un'altra.

python -m app.devices list
# id  persona  etichetta         stato                    ultimo accesso
# 1   Luca   iPhone di Luca  attivo dal 12/09/2026    12/09/2026 08:15
# 2   Mamma    iPhone di Mamma   chiave non ancora usata  -
# 3   Nonna    iPhone di Nonna   revocato il 14/09/2026   13/09/2026 19:02

python -m app.devices revoke 3
```

**Formato della chiave**: 16 simboli in 4 gruppi da 4, presi con
`secrets.choice` da un alfabeto di 30 simboli senza ambigui (niente 0/O,
1/I/L, U): `ABCDEFGHJKMNPQRSTVWXYZ23456789`. Circa 78 bit di casualita'. Non
piu' corta perche' deve reggere un tentativo offline su un dump del database
nella finestra prima del riscatto; non piu' lunga perche' la digita una
persona su una tastiera di iPhone.

Il comando `new`:
1. cerca la persona attiva per nome; se non c'e', errore ed esce con codice 1;
2. genera la chiave e inserisce in `devices` una riga con `person_id`,
   `label` e `key_hash = sha256(chiave)`; `token_hash`, `consumed_at` e
   `revoked_at` restano nulli;
3. stampa la chiave **una volta sola**. Non esiste modo di rileggerla.

**Consegna**: fuori dall'app, di persona. Il caso tipico e' Luca con il
telefono del familiare in mano: installa l'app, la apre, digita la chiave. A
voce o su carta va bene lo stesso, perche' la chiave vale per un solo riscatto
e non e' legata a nessun telefono finche' non viene usata. Da evitare le chat:
non per il segreto in se' (dopo l'uso e' inerte), ma perche' lascerebbe in
giro un segreto valido finche' nessuno lo usa.

**Scadenza**: nessuna. Una chiave generata e mai usata resta valida finche'
non viene revocata: `list` la mostra come "chiave non ancora usata", `revoke`
la annulla. Coerente con una consegna che avviene nei minuti successivi alla
generazione; un `expires_at` costerebbe una migrazione per un rischio che in
famiglia non esiste.

## 2. Riscattare la chiave: `POST /api/auth/redeem`

Unico endpoint sotto `/api` che **non** richiede identita': e' il modo in cui
un telefono la ottiene. Sta in `app/routers/auth.py`.

Riceve:

```json
{"key": "k7pm 3rwx-9hqd-t2fz"}
```

Normalizzazione prima di tutto (validator Pydantic in `schemas.py`, che usa
`normalize_key`): maiuscole, via spazi e trattini. Poi lunghezza 16 e
alfabeto; se fallisce, **422**.

Verifica, nell'ordine:

| condizione | risposta |
|---|---|
| `sha256(chiave)` non corrisponde a nessun `key_hash` | **401** `Chiave non riconosciuta.` |
| dispositivo con `revoked_at` valorizzato | **401** `Chiave non riconosciuta.` (una chiave revocata e' come inesistente) |
| persona del dispositivo non attiva | **401** `Chiave non riconosciuta.` |
| `consumed_at` gia' valorizzato | **409** `Chiave gia' usata. Chiedi a Luca una chiave nuova.` |

Il 409 e' distinto dal 401 perche' e' il caso che capitera' davvero (chiave
riscattata in Safari invece che nell'app installata, vedi §4) e chi lo legge
deve capire cosa fare. Non regala nulla a un estraneo: una chiave consumata e'
inerte comunque.

Successo:
1. genera il token: `secrets.token_urlsafe(32)`, 43 caratteri, 256 bit;
2. `UPDATE devices SET token_hash = ..., consumed_at = now, last_seen_at = now
   WHERE id = ? AND consumed_at IS NULL`;
3. risponde **200**:

```json
{
  "token": "...43 caratteri...",
  "person": {"id": 5, "name": "Nonna", "color": "#7C3AED", "is_active": true},
  "device": {"id": 3, "label": "iPhone di Nonna"}
}
```

Il token viaggia in chiaro **una volta sola**, qui. Il server ne conserva solo
l'hash.

**Due riscatti simultanei della stessa chiave.** Il controllo su `consumed_at`
fatto in lettura non basta: due richieste possono superarlo entrambe prima che
una scriva. La condizione `consumed_at IS NULL` ripetuta nella `WHERE`
dell'`UPDATE` decide davvero chi vince: SQLite serializza le scritture, quindi
una aggiorna una riga e l'altra ne aggiorna zero e riceve 409. Resta valido un
solo token, quello restituito dalla richiesta vincente.

Perche' il perdente riceva 409 e non un errore, pero', la sua `UPDATE` deve
**aspettare** il lock della vincente invece di arrendersi subito. Questo
dipende dal busy timeout della connessione, impostato esplicitamente in
`app/db.py` (`SQLITE_BUSY_TIMEOUT`, 5 secondi, lo stesso valore che il driver
userebbe di suo): a 0, che e' il default del motore SQLite, il perdente
riceverebbe "database is locked", cioe' un 500. Non c'entra invece la
transazione di lettura: con pysqlite una `SELECT` non ne apre nessuna, quindi
non esiste nessun "upgrade" da evitare.

Tentativi falliti: log `WARNING` con IP ed esito. Nessun rate limiting
applicativo: con 78 bit la forza bruta online non e' un rischio, e un limite
per IP si mette nel reverse proxy in Fase 5 se i log mostrano rumore.

## 3. Dopo il riscatto: il token e `get_current_person`

Ogni chiamata a `/api/*` porta l'header:

```
Authorization: Bearer <token>
```

`get_current_person` (`app/auth.py`) fa, nell'ordine:

```
1. Se c'e' "Authorization: Bearer <token>":
     device = riga di devices con token_hash == sha256(token)
     se manca, o non e' consumata, o revoked_at e' valorizzato,
     o la persona non e' attiva                               ->  401
     se last_seen_at e' nullo o piu' vecchio di 10 minuti     ->  aggiornalo
     ritorna device.person
2. Altrimenti, se APP_ENV != "production" e c'e' X-Person-Id:
     comportamento della Fase 1, invariato
3. Altrimenti  ->  401 "Dispositivo non autorizzato."
```

Note:
- Il Bearer ha la precedenza se arrivano entrambi: i test possono tenere
  l'header di default del client e aggiungere il token dove serve.
- In produzione la Fase 1 rispondeva **503** "Autenticazione non configurata"
  prima ancora di guardare gli header. Ora l'autenticazione esiste: in
  produzione un Bearer valido passa e tutto il resto e' **401**. Il 503
  sparisce.
- `last_seen_at` si aggiorna al massimo ogni 10 minuti (`LAST_SEEN_INTERVAL`)
  per non fare una scrittura a ogni poll della board (30 s per cinque
  telefoni). Basta per `list` e per capire se un telefono silenzioso e' fermo.
- I router restano identici: `CurrentPerson` e
  `dependencies=[Depends(get_current_person)]` continuano a funzionare.
- `GET /api/auth/me` restituisce la persona del chiamante. Serve al frontend
  all'avvio: dice chi sono e insieme verifica che il token sia ancora valido.

## 4. Dove vive il token sul telefono

Contesto: iPhone, Safari, app aggiunta alla schermata Home. Fatti che contano:

- Da iOS 16.4 ogni web app sulla schermata Home ha un **proprio contenitore di
  dati** (cookie, localStorage, IndexedDB), separato da Safari. Quindi **la
  chiave va riscattata dentro l'app installata**, non nella scheda Safari da
  cui la si installa. Riscattarla in Safari consuma la chiave e lascia l'app
  senza token: al secondo tentativo arriva 409 e serve una chiave nuova. Per
  questo la pagina della chiave avverte prima (§6).
- Cancellare l'icona cancella il contenitore: il token sparisce e serve una
  chiave nuova (conviene anche revocare il vecchio dispositivo, per pulizia).
- Il limite ITP di Safari (dati scritti da script cancellati dopo 7 giorni
  senza visite) vale per Safari, non per la web app installata, che ha un
  contatore proprio legato alle sue aperture. Per un'app aperta quasi ogni
  giorno non scatta.
- Il ripristino da backup su un telefono nuovo non garantisce di conservare
  questi dati: si assume che serva una chiave nuova.

**Il manifest e' un prerequisito di questa fase.** Senza
`manifest.webmanifest` con `display: standalone`, l'icona sulla Home e' un
segnalibro che apre Safari: niente contenitore separato e token soggetto al
limite dei 7 giorni. Il manifest serve comunque in Fase 4 per le push.

### Opzioni

**A. localStorage + header `Authorization: Bearer`** (scelta)

Il frontend salva il token in `localStorage["famiglia.token"]` e la funzione
`api()` lo mette nell'header.

Pro:
- Esplicito e verificabile: si vede in DevTools, si prova con curl, si testa
  con `TestClient(headers=...)` senza cookie jar.
- Funziona anche in HTTP semplice sulla rete di casa
  (`http://192.168.x.x:8000`), cioe' nelle prove sull'iPhone vero prima
  dell'HTTPS della Fase 5.
- La pagina possiede il token: in Fase 4 registrera' la sottoscrizione push
  con la stessa `api()`.
- Stesso meccanismo in sviluppo e in produzione.

Contro:
- Leggibile da JavaScript: un XSS ruberebbe il token. Mitigazioni gia' in
  atto: nessuno script di terzi, rendering solo con `textContent` (regola
  scritta in `app.js`), token per dispositivo revocabile. Rischio accettato
  per un'app familiare a cinque utenti.
- Il service worker (Fase 4) non vede localStorage. Non serve: la
  sottoscrizione la registra la pagina. Se un giorno il service worker
  dovesse chiamare API autenticate, il token si passa via IndexedDB o
  `postMessage`.

**B. Cookie `HttpOnly; Secure; SameSite=Strict` impostato dal server**

Pro: invisibile a JavaScript, allegato dal browser anche nel service worker,
e i cookie impostati via HTTP non rientrano nel limite ITP dei 7 giorni
nemmeno in Safari.

Contro: `Secure` impedisce di impostarlo su `http://192.168.x.x`, quindi le
prove sul telefono prima della Fase 5 richiederebbero un "Secure solo in
produzione", cioe' due comportamenti da tenere allineati; e' meno trasparente
da testare (cookie jar, `Set-Cookie` nelle asserzioni); `SameSite=Strict` e'
un vincolo in piu' da ricordare quando in Fase 4 si aprira' l'app da una
notifica; dimenticare il token dopo un 401 richiede un endpoint che cancelli
il cookie invece di un `localStorage.removeItem`.

**C. IndexedDB**: stesse proprieta' di A (stesso contenitore, stesso ITP) con
un'API piu' scomoda. Unico vantaggio, l'accesso dal service worker, non serve
ora e si puo' aggiungere in Fase 4 senza toccare il server.

**D. Token nell'URL di avvio**: l'icona conserva l'URL con cui e' stata
creata, quindi sopravviverebbe a tutto. Scartato: finisce in log e cronologia,
lo `start_url` del manifest e' statico per tutti, e la stessa persona
riaprirebbe quell'URL in Safari.

**E. Passkey / WebAuthn**: sicurezza migliore, ma richiede una libreria
server, una cerimonia di registrazione per ogni familiare e una UX che vale la
pena solo se l'uso reale decolla. Fuori scope.

### Scelta: A

Meno parti mobili e nessun comportamento condizionale tra sviluppo e
produzione, che e' quello che conta con un solo sviluppatore e prove in LAN
senza HTTPS. Il vantaggio di B (HttpOnly) protegge da un XSS che, senza script
di terzi e senza `innerHTML`, non ha vettori realistici qui. Se in futuro
servisse B, il passaggio e' contenuto: `redeem` imposta il cookie,
`get_current_person` lo legge al posto dell'header, `api()` smette di
allegarlo. Tabella e flusso della chiave non cambierebbero.

## 5. Revoca

`python -m app.devices revoke <id>` scrive `revoked_at`. Niente altro:
`key_hash` e `token_hash` restano (storia di cosa e' stato attivo, e i vincoli
di unicita' non si toccano). Non esiste "riattiva": si genera una chiave
nuova. Revocare due volte non cambia la data della prima revoca.

Effetti:
- **Token di un dispositivo revocato**: `get_current_person` risponde 401
  `Dispositivo non autorizzato.` a ogni richiesta successiva, senza eccezioni
  e senza cache, perche' il controllo sta nella query.
- **Chiave non ancora usata, revocata**: `redeem` risponde 401 come se non
  esistesse.
- **Frontend**: a un 401 su qualsiasi chiamata dimentica il token e mostra la
  pagina della chiave con "Questo telefono non e' piu' autorizzato. Chiedi una
  chiave nuova a Luca."

Quando revocare: telefono perso o cambiato, icona cancellata e reinstallata,
chiave generata per errore.

## 6. Pagina della chiave nel frontend

Non una pagina separata: una `<section id="key-page">` in `index.html`,
mostrata al posto del resto (`<div id="app">`) finche' manca il token. Una
sola URL (`/`), che resta lo `start_url` della PWA.

Contenuto:
- Titolo "Primo accesso" e una riga: "Inserisci la chiave che ti ha dato
  Luca. Serve una volta sola: da adesso in poi questo telefono verra'
  riconosciuto da solo."
- Avviso, solo se `navigator.standalone === false` (Safari su iOS, non l'app
  installata): "Prima aggiungi questa pagina alla schermata Home e apri l'app
  da li'. Altrimenti la chiave viene consumata da Safari e l'app resta senza
  accesso." Non blocca, e sul desktop `navigator.standalone` e' `undefined`,
  quindi l'avviso non compare.
- Un campo testo (`autocomplete="off"`, `autocapitalize="characters"`,
  `spellcheck="false"`, placeholder `ABCD-EFGH-JKMN-PQRS`) e un pulsante
  "Entra". Il server normalizza: minuscole e trattini mancanti vanno bene.
- Riga di errore con il `detail` del server.

Flusso in `app.js` (board, form voce e compiti restano invariati):
1. `boot()`: token in localStorage? No, mostra la pagina della chiave. Si',
   `GET /api/auth/me` da' la persona, poi `loadBoard()` come prima.
2. `api()`: header `Authorization: Bearer <token>`; un 401 diventa
   `Unauthorized`, che fa dimenticare il token e tornare alla pagina della
   chiave col messaggio.
3. Submit della chiave: `POST /api/auth/redeem` (senza identita'), poi salva
   il token ed entra. Su 401, 409 o 422 mostra il messaggio del server e
   lascia il campo compilato.
4. Il selettore "Sei:" **sparisce**: l'identita' arriva dal token, quindi
   quello spazio ora e' un'etichetta col nome della persona. Nessuna
   eccezione in sviluppo: con `X-Person-Id` si continua a lavorare da curl,
   dai test e da `/docs`, non dalla pagina.

Manifest (`frontend/manifest.webmanifest`, collegato da `index.html`):
`name`, `short_name`, `start_url: "/"`, `display: "standalone"`,
`background_color`, `theme_color` e un'icona. L'icona e' provvisoria
(`icon.svg`, cinque pallini come la board) e serve anche da
`apple-touch-icon`; la rifinitura estetica e le versioni PNG sono in Fase 7.

## 7. Percorso completo di un telefono nuovo

1. Luca: `python -m app.devices new --person Nonna --label "iPhone di
   Nonna"`, che stampa la chiave.
2. Sull'iPhone di Nonna: Safari, URL dell'app, Condividi, Aggiungi alla
   schermata Home.
3. Apre l'icona: pagina della chiave. Digita la chiave, tocca Entra.
4. Da ora in poi: apre l'icona e vede la board. Nessun passaggio in piu', mai.
5. Se perde il telefono: `python -m app.devices revoke 3`.

## 8. Cosa coprono i test

In `backend/tests/test_auth.py` e `backend/tests/test_devices.py`:

- `redeem`: chiave sconosciuta 401, revocata 401, persona disattivata 401,
  gia' consumata 409, formato errato 422; successo con un token che poi
  funziona su `/api/board`.
- **Due riscatti in parallelo** della stessa chiave (due thread, database su
  file): uno solo riceve 200, l'altro 409, e resta valido un solo token.
- Il valore effettivo di `PRAGMA busy_timeout` sulla connessione, da cui quel
  409 dipende.
- Bearer: token valido risolve la persona giusta; token inventato 401;
  dispositivo revocato 401; precedenza del Bearer su `X-Person-Id`.
- Produzione (`APP_ENV=production`): solo Bearer; senza Bearer 401, non piu'
  503.
- `last_seen_at`: scritto al riscatto, poi aggiornato al piu' ogni 10 minuti
  (con l'orologio finto di `conftest.py`).
- Script: `new` su persona inesistente, `list` con i tre stati, `revoke`
  idempotente.
- I test della Fase 1 e 2 restano invariati: `conftest.py` continua a usare
  `X-Person-Id`.

La pagina della chiave si prova a mano sull'iPhone in LAN: e' l'unica parte
che i test non coprono.
