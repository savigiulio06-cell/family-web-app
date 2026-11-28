"use strict";

// Frontend statico: nessun framework, nessun build step.
// La pagina e' servita dallo stesso processo FastAPI che espone le API
// (vedi app/main.py), quindi le fetch usano percorsi relativi e non c'e' CORS.
//
// Fase 3: l'identita' arriva dal token del dispositivo, salvato in
// localStorage al primo accesso e inviato come "Authorization: Bearer".
// Finche' il token manca (o non e' piu' valido) si vede solo la pagina della
// chiave. Vedi docs/accesso.md.
//
// Fase 4: i compiti si creano, si prendono in carico e si chiudono da qui, e
// il telefono puo' iscriversi alle notifiche push. Vedi docs/notifiche.md.
//
// Aree personali: chi gestisce qualcuno (Person.managed_by_id, es. la mamma
// per Sofia e Giorgia) sceglie nel form per chi inserire la voce, e la tab "La
// mia area" mostra solo se' e le persone gestite. I bottoni Modifica/Elimina
// seguono chi ha inserito la voce (created_by_id), come il backend.
//
// Programma fisso: gli impegni che si ripetono ogni settimana. Due viste:
// - "La mia area": lo strumento per costruire il programma, una persona alla
//   volta (io o chi gestisco), con form e bottone elimina;
// - "Tutti": il calendario settimanale, sola lettura, piu' persone insieme
//   (checkbox), con accanto allo slot l'eventuale variazione dichiarata in
//   board per quel giorno di questa settimana.
// Nessun confronto automatico con le voci: chi devia dal solito lo dichiara
// con la casella "Variazione dal programma", e la board mostra un avviso
// finche' non lo si chiude (solo per questa sessione).
//
// Case (tab "Case", docs/case.md): le tre case di famiglia. Prenotazioni a
// giorni interi ("YYYY-MM-DD", niente UTC), non esclusive, con partecipanti
// scelti liberamente; due viste a scelta (griglia mensile di una casa, o
// elenco di tutte), ricordata in localStorage. La priorita' dei proprietari
// e' solo una segnalazione: il server avvisa via push chi ha gia' prenotato,
// e qui compare un avviso se si prenota sopra una prioritaria. Cambusa: una
// checklist per casa, di tutti, senza notifiche.

const TZ = "Europe/Rome"; // il backend parla solo UTC: la conversione e' qui.
const TOKEN_KEY = "famiglia.token";
const BOOKINGS_VIEW_KEY = "famiglia.bookingsView"; // "calendar" | "list"
// Fin dove scorre il calendario delle case, in mesi da quello corrente.
const MONTHS_SPAN = 12;
const REFRESH_MS = 30000;

const STATUS_LABEL = {
  free: "libero",
  available: "disponibile",
  busy: "occupato",
};

// 0 = lunedi' ... 6 = domenica, come WeeklySlot.weekday nel backend.
const WEEKDAYS = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"];

let token = null;
let meId = null;
let peopleById = new Map();
// L'ultima board ricevuta: il cambio tab la rifiltra senza rifare la fetch.
let board = null;
let activeTab = "all"; // "all" | "mine"
// L'avviso "ci sono variazioni" chiuso resta chiuso finche' la pagina vive.
let variationDismissed = false;
// Calendario settimanale (tab "Tutti"): tutti gli slot di tutti, presi con
// una fetch sola, e le persone spuntate. Le checkbox rifiltrano senza fetch.
let allSlots = [];
let recurringTasks = []; // i modelli dei compiti ricorrenti, elencati in "Tutti"
let calendarSelected = null; // Set<person id>, riempito al primo renderBoard
let calendarKnown = new Set(); // persone gia' proposte come checkbox
// Case: tutte le prenotazioni della finestra (un anno indietro, uno avanti,
// tutte le case) con una fetch sola; casa, mese e vista filtrano qui.
let houses = [];
let housesById = new Map();
let allBookings = [];
let products = [];
let selectedHouseId = null; // null = tutte le case (solo nell'elenco)
let houseSubtab = "bookings"; // "bookings" | "pantry"
let bookingsView = "calendar"; // "calendar" | "list", da localStorage
let monthCursor = null; // primo giorno del mese mostrato

const el = {
  keyPage: document.getElementById("key-page"),
  keyForm: document.getElementById("key-form"),
  key: document.getElementById("key"),
  keyError: document.getElementById("key-error"),
  standaloneHint: document.getElementById("standalone-hint"),
  app: document.getElementById("app"),
  me: document.getElementById("me"),
  refresh: document.getElementById("refresh"),
  enablePush: document.getElementById("enable-push"),
  pushState: document.getElementById("push-state"),
  testPush: document.getElementById("test-push"),
  updated: document.getElementById("updated"),
  error: document.getElementById("error"),
  board: document.getElementById("board"),
  tabAll: document.getElementById("tab-all"),
  tabMine: document.getElementById("tab-mine"),
  tasks: document.getElementById("tasks"),
  taskEditor: document.getElementById("task-editor"),
  taskForm: document.getElementById("task-form"),
  taskTitle: document.getElementById("task-title"),
  taskDue: document.getElementById("task-due"),
  taskRemind: document.getElementById("task-remind"),
  taskRecurring: document.getElementById("task-recurring"),
  taskDueRow: document.getElementById("task-due-row"),
  taskRemindRow: document.getElementById("task-remind-row"),
  taskWeekdaysRow: document.getElementById("task-weekdays-row"),
  taskWeekdays: document.getElementById("task-weekdays"),
  taskDueTimeRow: document.getElementById("task-due-time-row"),
  taskDueTime: document.getElementById("task-due-time"),
  taskRemindTimeRow: document.getElementById("task-remind-time-row"),
  taskRemindTime: document.getElementById("task-remind-time"),
  recurringBlock: document.getElementById("recurring-block"),
  recurringSummary: document.getElementById("recurring-summary"),
  recurringTasks: document.getElementById("recurring-tasks"),
  form: document.getElementById("entry-form"),
  entryEditor: document.getElementById("entry-editor"),
  formTitle: document.getElementById("form-title"),
  entryId: document.getElementById("entry-id"),
  entryPersonRow: document.getElementById("entry-person-row"),
  entryPeople: document.getElementById("entry-people"),
  label: document.getElementById("label"),
  startAt: document.getElementById("start-at"),
  endAt: document.getElementById("end-at"),
  isAvailable: document.getElementById("is-available"),
  isVariation: document.getElementById("is-variation"),
  cancel: document.getElementById("cancel"),
  variationBanner: document.getElementById("variation-banner"),
  dismissVariation: document.getElementById("dismiss-variation"),
  calendarSection: document.getElementById("calendar-section"),
  calendarPeople: document.getElementById("calendar-people"),
  calendar: document.getElementById("calendar"),
  slotSection: document.getElementById("slot-section"),
  slotPersonRow: document.getElementById("slot-person-row"),
  slotPerson: document.getElementById("slot-person"),
  slots: document.getElementById("slots"),
  slotForm: document.getElementById("slot-form"),
  slotPeopleRow: document.getElementById("slot-people-row"),
  slotPeople: document.getElementById("slot-people"),
  slotWeekdays: document.getElementById("slot-weekdays"),
  slotLabel: document.getElementById("slot-label"),
  slotLocation: document.getElementById("slot-location"),
  slotStart: document.getElementById("slot-start"),
  slotEnd: document.getElementById("slot-end"),
  tabHouses: document.getElementById("tab-houses"),
  boardSection: document.getElementById("board-section"),
  taskSection: document.getElementById("task-section"),
  housesSection: document.getElementById("houses-section"),
  housesEmpty: document.getElementById("houses-empty"),
  houseSelect: document.getElementById("house-select"),
  subtabBookings: document.getElementById("subtab-bookings"),
  subtabPantry: document.getElementById("subtab-pantry"),
  bookingsPanel: document.getElementById("bookings-panel"),
  pantryPanel: document.getElementById("pantry-panel"),
  viewCalendar: document.getElementById("view-calendar"),
  viewList: document.getElementById("view-list"),
  bookingWarning: document.getElementById("booking-warning"),
  bookingCalendar: document.getElementById("booking-calendar"),
  monthPrev: document.getElementById("month-prev"),
  monthNext: document.getElementById("month-next"),
  monthTitle: document.getElementById("month-title"),
  monthGrid: document.getElementById("month-grid"),
  monthList: document.getElementById("month-list"),
  bookingList: document.getElementById("booking-list"),
  bookingEditor: document.getElementById("booking-editor"),
  bookingForm: document.getElementById("booking-form"),
  bookingFormTitle: document.getElementById("booking-form-title"),
  bookingId: document.getElementById("booking-id"),
  bookingHouse: document.getElementById("booking-house"),
  bookingStart: document.getElementById("booking-start"),
  bookingEnd: document.getElementById("booking-end"),
  bookingPeople: document.getElementById("booking-people"),
  bookingNote: document.getElementById("booking-note"),
  bookingPriorityRow: document.getElementById("booking-priority-row"),
  bookingPriority: document.getElementById("booking-priority"),
  bookingCancel: document.getElementById("booking-cancel"),
  products: document.getElementById("products"),
  productForm: document.getElementById("product-form"),
  productName: document.getElementById("product-name"),
};

// --- Chiamate al backend ---------------------------------------------------

/** Segnala un token rifiutato: fa tornare alla pagina della chiave. */
class Unauthorized extends Error {}

/** Unico punto che parla con le API: aggiunge l'identita' e normalizza gli errori. */
async function api(path, { method = "GET", body = null } = {}) {
  const headers = { Authorization: `Bearer ${token}` };
  if (body !== null) headers["Content-Type"] = "application/json";

  const res = await fetch(path, {
    method,
    headers,
    body: body === null ? null : JSON.stringify(body),
  });

  if (res.status === 401) throw new Unauthorized(await errorMessage(res));
  if (!res.ok) throw new Error(await errorMessage(res));
  // DELETE risponde 204, le azioni push 201/202: nessuna ha un corpo.
  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

/** FastAPI usa `detail`: una stringa per gli errori nostri, una lista per i 422. */
async function errorMessage(res) {
  let detail;
  try {
    detail = (await res.json()).detail;
  } catch {
    return `Errore ${res.status}`;
  }
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => `${(d.loc || []).slice(-1)}: ${d.msg}`).join("; ");
  }
  return `Errore ${res.status}`;
}

// --- Tempo -----------------------------------------------------------------

/** Da <input type="datetime-local"> (ora locale, senza fuso) a UTC aware: il backend rifiuta i naive. */
function toIso(inputValue) {
  return new Date(inputValue).toISOString();
}

/** Da UTC a "YYYY-MM-DDTHH:mm" locale, per riempire un datetime-local (non usare toISOString: darebbe UTC). */
function toInputValue(iso) {
  const d = new Date(iso);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function fmt(iso) {
  return new Date(iso).toLocaleString("it-IT", {
    timeZone: TZ,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtRange(startAt, endAt) {
  return endAt ? `${fmt(startAt)} → ${fmt(endAt)}` : `${fmt(startAt)} → (aperta)`;
}

// --- Messaggi --------------------------------------------------------------

function showError(message) {
  el.error.textContent = message;
  el.error.hidden = false;
}

function clearError() {
  el.error.hidden = true;
}

// --- Rendering -------------------------------------------------------------
// Sempre createElement + textContent: le label le scrivono altre persone,
// mai innerHTML su dati che arrivano dal server.

function button(text, onClick, className = "button-quiet") {
  const b = document.createElement("button");
  b.type = "button";
  b.className = className;
  b.textContent = text;
  b.addEventListener("click", onClick);
  return b;
}

/** Tiene il bottone disabilitato, con un testo che dice che si sta lavorando,
 *  finche' `run` non ha finito. Senza, un secondo tocco "perche' non succede
 *  niente" rimanda la richiesta: per un compito, una seconda push a tutti. */
async function whileBusy(btn, busyText, run) {
  const text = btn.textContent;
  btn.disabled = true;
  btn.textContent = busyText;
  btn.setAttribute("aria-busy", "true");
  try {
    await run();
  } finally {
    btn.disabled = false;
    btn.textContent = text;
    btn.removeAttribute("aria-busy");
  }
}

/** Il bottone di invio di un form, da bloccare con whileBusy. */
function submitButton(form) {
  return form.querySelector('button[type="submit"]');
}

/** I valori (numerici) delle caselle spuntate dentro un contenitore. */
function checkedValues(container) {
  return [...container.querySelectorAll("input:checked")].map((box) => Number(box.value));
}

/** Una casella per persona, "Io" per me: per inserire la stessa cosa a piu' persone. */
function renderPersonChecks(container, personIds, checkedIds, disabled = false) {
  container.replaceChildren(
    ...personIds.map((id) => {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = String(id);
      box.checked = checkedIds.has(id);
      box.disabled = disabled;
      const person = peopleById.get(id);
      label.append(box, id === meId ? "Io" : person ? person.name : `#${id}`);
      return label;
    })
  );
}

/** Sette caselle Lun-Dom, per scegliere piu' giorni insieme. Si leggono con checkedValues. */
function renderWeekdayPicker(container) {
  container.replaceChildren(
    ...WEEKDAYS.map((name, weekday) => {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = String(weekday);
      box.setAttribute("aria-label", name);
      label.append(box, name.slice(0, 3));
      return label;
    })
  );
}

/** Una POST per corpo, una dopo l'altra: una riga per persona (e per giorno),
 *  mai una condivisa. Alla prima che fallisce si ferma, e l'errore dice quante
 *  erano gia' salvate (`err.saved`): chi chiama ricarica la vista, poi lo mostra. */
async function postEach(path, bodies) {
  let saved = 0;
  try {
    for (const body of bodies) {
      await api(path, { method: "POST", body });
      saved += 1;
    }
  } catch (err) {
    if (saved > 0 && !(err instanceof Unauthorized)) {
      err.message = `Salvati ${saved} su ${bodies.length}, poi: ${err.message}`;
    }
    err.saved = saved;
    throw err;
  }
}

/** Una voce, con i pulsanti solo se l'ho inserita io (created_by_id, non person_id:
 *  la voce di Giorgia scritta dalla mamma la modifica solo la mamma). */
function renderEntry(entry, canEdit) {
  const wrap = document.createElement("div");
  wrap.className = "entry";

  const text = document.createElement("div");
  text.className = "entry-title";
  const strong = document.createElement("strong");
  strong.className = "entry-label";
  strong.textContent = entry.label;
  text.append(strong);
  if (entry.is_available) {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = "disponibile comunque";
    text.append(" ", tag);
  }
  if (entry.is_variation) {
    const tag = document.createElement("span");
    tag.className = "tag tag-variation";
    tag.textContent = "variazione dal programma";
    text.append(" ", tag);
  }

  const when = document.createElement("div");
  when.className = "entry-time muted";
  when.textContent = fmtRange(entry.start_at, entry.end_at);

  wrap.append(text, when);

  if (canEdit) {
    const actions = document.createElement("div");
    actions.className = "actions";
    actions.append(button("Modifica", () => startEdit(entry)));
    if (entry.end_at === null && new Date(entry.start_at) <= new Date()) {
      actions.append(button("Chiudi adesso", () => closeNow(entry)));
    }
    actions.append(button("Elimina", () => removeEntry(entry), "button-danger"));
    wrap.append(actions);
  }

  return wrap;
}

/** Posso modificare questa voce? Conta chi l'ha inserita, non di chi e'. */
function canEditEntry(entry) {
  return entry.created_by_id === meId;
}

function renderPerson(row) {
  // La card evidenziata e' la *mia* identita' (di chi e' la riga); i bottoni
  // sulle singole voci invece dipendono da chi le ha inserite.
  const isMine = row.person.id === meId;

  const card = document.createElement("article");
  card.className = isMine ? "person mine" : "person";
  if (row.person.color) card.style.setProperty("--person-color", row.person.color);

  const head = document.createElement("div");
  head.className = "person-head";

  const dot = document.createElement("span");
  dot.className = "dot";
  if (row.person.color) dot.style.backgroundColor = row.person.color;

  const name = document.createElement("strong");
  name.className = "person-name";
  name.textContent = row.person.name;
  if (isMine) {
    const self = document.createElement("span");
    self.className = "self-label";
    self.textContent = " · tu";
    name.append(self);
  }

  const badge = document.createElement("span");
  badge.className = `badge badge-${row.status}`;
  badge.textContent = STATUS_LABEL[row.status] || row.status;

  head.append(dot, name, badge);
  card.append(head);

  if (row.current) {
    const current = renderEntry(row.current, canEditEntry(row.current));
    current.classList.add("entry-current");
    card.append(current);
  } else {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "Nessuna voce in corso.";
    card.append(none);
  }

  if (row.upcoming.length > 0) {
    const upcoming = document.createElement("div");
    upcoming.className = "upcoming";
    const title = document.createElement("h4");
    title.textContent = "Prossimi impegni";
    const list = document.createElement("div");
    list.className = "upcoming-list";
    for (const entry of row.upcoming) list.append(renderEntry(entry, canEditEntry(entry)));
    upcoming.append(title, list);
    card.append(upcoming);
  }

  return card;
}

/** Le righe della board da mostrare nella tab attiva. Funzione pura: nessuna fetch. */
function visibleRows(rows) {
  if (activeTab === "mine") {
    return rows.filter(
      (row) => row.person.id === meId || row.person.managed_by_id === meId
    );
  }
  return rows;
}

function renderPeople(rows) {
  if (rows.length === 0) {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "Nessuno da mostrare.";
    el.board.replaceChildren(none);
    return;
  }
  el.board.replaceChildren(...rows.map(renderPerson));
}

function setTab(tab) {
  activeTab = tab;
  const tabs = { all: el.tabAll, mine: el.tabMine, houses: el.tabHouses };
  for (const [name, button] of Object.entries(tabs)) {
    button.classList.toggle("active", tab === name);
    button.setAttribute("aria-selected", String(tab === name));
  }
  // Il calendario di tutti sta in "Tutti", lo strumento per costruire il
  // proprio programma in "La mia area"; "Case" e' una sezione a se'.
  // Board e compiti aperti si vedono in entrambe le prime due, ma ogni form
  // "Aggiungi" in una sola: le attivita' in "La mia area", i compiti in "Tutti".
  el.boardSection.hidden = tab === "houses";
  el.entryEditor.hidden = tab !== "mine";
  el.taskSection.hidden = tab === "houses";
  el.taskEditor.hidden = tab !== "all";
  updateRecurringVisibility();
  el.calendarSection.hidden = tab !== "all";
  el.slotSection.hidden = tab !== "mine";
  el.housesSection.hidden = tab !== "houses";
  if (tab === "houses") {
    loadHousesSection();
    return;
  }
  if (board !== null) {
    renderPeople(visibleRows(board.people));
    // Tornando su "Tutti" si ricaricano gli slot: in "La mia area" potrebbero
    // essere cambiati. Le checkbox, invece, non rifanno mai la fetch.
    if (tab === "all") {
      loadAllSlots();
      loadRecurringTasks();
    }
    if (tab === "mine") loadSlots();
  }
}

/** Le persone di cui inserisco le voci al posto loro (Sofia e Giorgia per la mamma). */
function managedByMe() {
  return [...peopleById.values()].filter((p) => p.managed_by_id === meId);
}

/** Riempie "Per chi": una casella per me e una per ogni persona gestita, per
 *  inserire la stessa attivita' a piu' persone insieme. Chi non gestisce
 *  nessuno non lo vede: avrebbe solo "Io". */
function populateEntryPeople() {
  // In modifica c'e' solo la casella di chi e' la voce, bloccata (startEdit):
  // si riallinea al prossimo reset del form.
  if (el.entryId.value) return;
  const managed = managedByMe();
  // Il giro periodico ridisegna le caselle: resta la scelta in corso, e al
  // primo giro (contenitore vuoto) si parte da "Io".
  const checked = el.entryPeople.childElementCount === 0
    ? new Set([meId])
    : new Set(checkedValues(el.entryPeople));
  renderPersonChecks(el.entryPeople, [meId, ...managed.map((p) => p.id)], checked);
  el.entryPersonRow.hidden = managed.length === 0;
}

function renderBoard(data) {
  board = data;
  peopleById = new Map(board.people.map((row) => [row.person.id, row.person]));
  populateEntryPeople();
  renderPeople(visibleRows(board.people));
  renderTasks(board.open_tasks);
  updateVariationBanner();
  populateSlotPersonSelect();
  // Al primo giro tutti spuntati; poi la scelta resta quella dell'utente
  // (le persone nuove che comparissero in board partono spuntate).
  if (calendarSelected === null) calendarSelected = new Set();
  renderCalendarPeople();
  renderCalendar();
  el.updated.textContent = `aggiornato alle ${new Date().toLocaleTimeString("it-IT", { timeZone: TZ })}`;
}

/** Compiti condivisi, con i bottoni per prenderli in carico e chiuderli. */
function renderTasks(tasks) {
  if (tasks.length === 0) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "Nessun compito aperto.";
    el.tasks.replaceChildren(li);
    return;
  }

  el.tasks.replaceChildren(
    ...tasks.map((task) => {
      const li = document.createElement("li");
      li.className = "task-item";
      const main = document.createElement("div");
      main.className = "task-main";
      const title = document.createElement("strong");
      title.className = "task-title";
      title.textContent = task.title;

      const when = document.createElement("div");
      when.className = "task-due muted";
      when.textContent = `Entro ${fmt(task.due_at)}`;

      main.append(title, when);

      if (task.claimed_by_id !== null) {
        const who = peopleById.get(task.claimed_by_id);
        const tag = document.createElement("span");
        tag.className = "task-owner tag";
        tag.textContent = `Se ne occupa ${who ? who.name : `#${task.claimed_by_id}`}`;
        main.append(tag);
      }
      li.append(main);

      // Sui compiti vale la fiducia familiare: chiunque puo' prenderli,
      // rilasciarli, chiuderli ed eliminarli, anche se non li ha creati lui.
      const actions = document.createElement("div");
      actions.className = "actions";
      if (task.claimed_by_id === null) {
        actions.append(button("Ci vado io", (e) => taskAction(e.currentTarget, task, "claim"), "button-secondary"));
      } else if (task.claimed_by_id === meId) {
        actions.append(button("Non ci vado più", (e) => taskAction(e.currentTarget, task, "unclaim")));
      }
      actions.append(button("Fatto", (e) => taskAction(e.currentTarget, task, "done")));
      actions.append(button("Elimina", (e) => removeTask(e.currentTarget, task), "button-danger"));
      li.append(actions);

      return li;
    })
  );
}

// --- Azioni sulle voci -----------------------------------------------------

async function loadBoard() {
  try {
    renderBoard(await api("/api/board"));
    clearError();
  } catch (err) {
    handle(err);
  }
}

function resetForm() {
  el.form.reset();
  el.entryId.value = "";
  el.formTitle.textContent = "Nuova attività";
  el.entryEditor.querySelector("summary").textContent = "Aggiungi attività";
  el.cancel.hidden = true;
  // Svuotate, le caselle ripartono da "Io" (form.reset le lascerebbe tutte vuote).
  el.entryPeople.replaceChildren();
  populateEntryPeople();
}

function startEdit(entry) {
  // Il form delle attivita' vive solo in "La mia area": "Modifica" premuto in
  // "Tutti" ci porta li'. Le voci che posso modificare sono mie o di chi
  // gestisco, quindi la loro card c'e' anche li'.
  if (activeTab !== "mine") el.tabMine.click();
  el.entryId.value = String(entry.id);
  // La modifica resta di una persona sola: una casella, quella di chi e' la
  // voce, spuntata e bloccata (una voce non si sposta a un'altra persona).
  renderPersonChecks(el.entryPeople, [entry.person_id], new Set([entry.person_id]), true);
  el.entryPersonRow.hidden = managedByMe().length === 0;
  el.label.value = entry.label;
  el.startAt.value = toInputValue(entry.start_at);
  el.endAt.value = entry.end_at ? toInputValue(entry.end_at) : "";
  el.isAvailable.checked = entry.is_available;
  el.isVariation.checked = entry.is_variation;
  el.formTitle.textContent = "Modifica attività";
  el.entryEditor.querySelector("summary").textContent = "Modifica attività";
  el.cancel.hidden = false;
  el.entryEditor.open = true;
  el.label.focus();
}

async function onSubmit(event) {
  event.preventDefault();
  const id = el.entryId.value;
  const body = {
    label: el.label.value.trim(),
    is_available: el.isAvailable.checked,
    is_variation: el.isVariation.checked,
  };
  if (el.startAt.value) body.start_at = toIso(el.startAt.value);

  if (id) {
    // In modifica, il campo fine svuotato significa "riapri la voce":
    // un end_at null verrebbe ignorato dal backend, serve clear_end.
    if (el.endAt.value) body.end_at = toIso(el.endAt.value);
    else body.clear_end = true;
  } else if (el.endAt.value) {
    body.end_at = toIso(el.endAt.value);
  }

  // In creazione, una voce per ogni persona spuntata. person_id solo se non
  // sono io: il default del backend resta "di chi chiama". Senza caselle (chi
  // non gestisce nessuno) la voce e' mia.
  const personIds = el.entryPersonRow.hidden ? [meId] : checkedValues(el.entryPeople);
  if (!id && personIds.length === 0) {
    showError("Scegli per chi è l'attività.");
    return;
  }
  const bodies = personIds.map((personId) =>
    personId === meId ? body : { ...body, person_id: personId }
  );

  await whileBusy(submitButton(el.form), "Salvataggio…", async () => {
    try {
      if (id) await api(`/api/entries/${id}`, { method: "PATCH", body });
      else await postEach("/api/entries", bodies);
      resetForm();
      clearError();
      await loadBoard();
    } catch (err) {
      if (err.saved) await loadBoard();
      handle(err);
    }
  });
}

async function closeNow(entry) {
  try {
    await api(`/api/entries/${entry.id}`, {
      method: "PATCH",
      body: { end_at: new Date().toISOString() },
    });
    clearError();
    await loadBoard();
  } catch (err) {
    handle(err);
  }
}

async function removeEntry(entry) {
  if (!confirm(`Eliminare la voce "${entry.label}"?`)) return;
  try {
    await api(`/api/entries/${entry.id}`, { method: "DELETE" });
    if (el.entryId.value === String(entry.id)) resetForm();
    clearError();
    await loadBoard();
  } catch (err) {
    handle(err);
  }
}

// --- Variazioni dal programma ----------------------------------------------

/** L'avviso compare se una voce in board (in corso o prossima) e' segnata come variazione. */
function updateVariationBanner() {
  const any = board.people.some(
    (row) =>
      (row.current !== null && row.current.is_variation) ||
      row.upcoming.some((e) => e.is_variation)
  );
  el.variationBanner.hidden = variationDismissed || !any;
}

function onDismissVariation() {
  variationDismissed = true;
  el.variationBanner.hidden = true;
}

// --- Calendario settimanale fisso (tab "Tutti") ------------------------------

/** Una checkbox per persona attiva; chi compare per la prima volta parte spuntato. */
function renderCalendarPeople() {
  el.calendarPeople.replaceChildren(
    ...board.people.map((row) => {
      const id = row.person.id;
      if (!calendarKnown.has(id)) {
        calendarKnown.add(id);
        calendarSelected.add(id);
      }
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = calendarSelected.has(id);
      box.dataset.personId = String(id);
      box.addEventListener("change", () => {
        if (box.checked) calendarSelected.add(id);
        else calendarSelected.delete(id);
        renderCalendar(); // solo il calendario, nessuna fetch
      });
      label.append(box, row.person.id === meId ? "Io" : row.person.name);
      return label;
    })
  );
}

/** Da Date.getDay() (0 = domenica) alla convenzione di WeeklySlot (0 = lunedi'). */
function weekdayOf(iso) {
  return (new Date(iso).getDay() + 6) % 7;
}

/** Lunedi' 00:00 di questa settimana (ora locale). */
function startOfThisWeek() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d;
}

/** Le voci "variazione" di una persona che iniziano quel giorno di questa settimana. */
function variationsFor(personId, weekday) {
  const row = board.people.find((r) => r.person.id === personId);
  if (!row) return [];
  const from = startOfThisWeek();
  const to = new Date(from);
  to.setDate(to.getDate() + 7);
  const entries = row.current ? [row.current, ...row.upcoming] : row.upcoming;
  return entries.filter((e) => {
    const start = new Date(e.start_at);
    return e.is_variation && start >= from && start < to && weekdayOf(e.start_at) === weekday;
  });
}

function fmtSlotTimes(slot) {
  if (slot.start_time !== null && slot.end_time !== null) {
    return `${fmtTime(slot.start_time)} → ${fmtTime(slot.end_time)}`;
  }
  if (slot.start_time !== null) return `dalle ${fmtTime(slot.start_time)}`;
  return null;
}

function variationTag(entry) {
  const tag = document.createElement("span");
  tag.className = "tag tag-variation";
  tag.textContent = `variazione: ${entry.label}`;
  return tag;
}

/** Sette colonne, una per giorno, con gli slot delle persone spuntate. Nessuna fetch. */
function renderCalendar() {
  const days = WEEKDAYS.map((name, weekday) => {
    const block = document.createElement("section");
    block.className = "day";
    const title = document.createElement("h3");
    title.className = "day-title";
    title.textContent = name;
    block.append(title);

    const slots = allSlots.filter(
      (s) => s.weekday === weekday && calendarSelected.has(s.person_id)
    );
    // Persone spuntate con una variazione quel giorno ma senza uno slot
    // fisso a cui appenderla: la si mostra lo stesso, su una riga sua.
    const flagged = new Set(slots.map((s) => s.person_id));
    const orphans = [...calendarSelected]
      .filter((id) => !flagged.has(id))
      .flatMap((id) => variationsFor(id, weekday).map((e) => ({ personId: id, entry: e })));

    if (slots.length === 0 && orphans.length === 0) {
      const none = document.createElement("p");
      none.className = "day-empty muted";
      none.textContent = "Niente di fisso.";
      block.append(none);
      return block;
    }

    const list = document.createElement("ul");
    list.className = "day-events";
    for (const slot of slots) {
      const li = document.createElement("li");
      li.className = "calendar-event";
      const who = peopleById.get(slot.person_id);
      if (who && who.color) li.style.setProperty("--person-color", who.color);
      const name = document.createElement("strong");
      name.className = "calendar-person";
      name.textContent = who ? who.name : `#${slot.person_id}`;
      li.append(name);
      const times = fmtSlotTimes(slot);
      if (times) {
        const when = document.createElement("div");
        when.className = "calendar-time";
        when.textContent = times;
        li.append(when);
      }
      const activity = document.createElement("div");
      activity.className = "calendar-activity";
      activity.textContent = slot.label;
      li.append(activity);
      if (slot.location) {
        const location = document.createElement("div");
        location.className = "calendar-location muted";
        location.textContent = slot.location;
        li.append(location);
      }
      const variations = document.createElement("div");
      variations.className = "calendar-variations";
      for (const entry of variationsFor(slot.person_id, weekday)) {
        variations.append(variationTag(entry));
      }
      if (variations.childElementCount > 0) li.append(variations);
      list.append(li);
    }
    for (const { personId, entry } of orphans) {
      const li = document.createElement("li");
      li.className = "calendar-event calendar-event-variation";
      const who = peopleById.get(personId);
      if (who && who.color) li.style.setProperty("--person-color", who.color);
      const name = document.createElement("strong");
      name.className = "calendar-person";
      name.textContent = who ? who.name : `#${personId}`;
      const variations = document.createElement("div");
      variations.className = "calendar-variations";
      variations.append(variationTag(entry));
      li.append(name, variations);
      list.append(li);
    }
    block.append(list);
    return block;
  });
  el.calendar.replaceChildren(...days);
}

/** Tutti gli slot di tutti, una fetch sola: il filtro per persona lo fanno le checkbox. */
async function loadAllSlots() {
  try {
    allSlots = await api("/api/weekly-slots");
    clearError();
  } catch (err) {
    handle(err);
    return;
  }
  if (board !== null) renderCalendar();
}

// --- Programma fisso (tab "La mia area") -------------------------------------

/** Posso inserire impegni fissi (e voci) per questa persona? Stessa regola del backend. */
function canCreateFor(personId) {
  if (personId === meId) return true;
  const person = peopleById.get(personId);
  return person !== undefined && person.managed_by_id === meId;
}

/** "Programma di": io e chi gestisco, qualunque sia la tab. Chi non gestisce
 *  nessuno non lo vede, come "Per chi" nelle attivita'. */
function populateSlotPersonSelect() {
  const current = el.slotPerson.value;
  const option = (value, text) => {
    const o = document.createElement("option");
    o.value = String(value);
    o.textContent = text;
    return o;
  };
  el.slotPerson.replaceChildren(
    option(meId, "Io"),
    ...managedByMe().map((p) => option(p.id, p.name))
  );
  // Come sopra: al primo giro, o se la persona scelta non c'e' piu', "Io".
  el.slotPerson.value = current;
  if (el.slotPerson.value === "") el.slotPerson.value = String(meId);
  el.slotPersonRow.hidden = managedByMe().length === 0;
  el.slotForm.hidden = !canCreateFor(Number(el.slotPerson.value));
  populateSlotPeople();
}

/** "Per chi" del form: io e chi gestisco, anche piu' d'uno. Parte dalla persona
 *  del selettore qui sopra, poi resta la scelta dell'utente fino al salvataggio. */
function populateSlotPeople() {
  const managed = managedByMe();
  const checked = el.slotPeople.childElementCount === 0
    ? new Set([Number(el.slotPerson.value)])
    : new Set(checkedValues(el.slotPeople));
  renderPersonChecks(el.slotPeople, [meId, ...managed.map((p) => p.id)], checked);
  el.slotPeopleRow.hidden = managed.length === 0;
}

function fmtTime(value) {
  // "18:00:00" dal backend -> "18:00"
  return value === null ? null : value.slice(0, 5);
}

function renderSlot(slot) {
  const wrap = document.createElement("div");
  wrap.className = "slot";

  const text = document.createElement("div");
  text.className = "slot-title";
  const strong = document.createElement("strong");
  strong.textContent = slot.label;
  text.append(strong);
  if (slot.location) text.append(` · ${slot.location}`);

  const when = document.createElement("div");
  when.className = "slot-time muted";
  if (slot.start_time !== null && slot.end_time !== null) {
    when.textContent = `${fmtTime(slot.start_time)} → ${fmtTime(slot.end_time)}`;
  } else if (slot.start_time !== null) {
    when.textContent = `dalle ${fmtTime(slot.start_time)}`;
  } else {
    when.textContent = "tutto il giorno";
  }

  wrap.append(text, when);

  if (slot.created_by_id === meId) {
    const actions = document.createElement("div");
    actions.className = "actions";
    actions.append(button("Elimina", () => removeSlot(slot), "button-danger"));
    wrap.append(actions);
  }
  return wrap;
}

/** Gli impegni della persona scelta, raggruppati per giorno (il backend li manda gia' in ordine). */
function renderSlots(slots) {
  if (slots.length === 0) {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "Nessun impegno fisso.";
    el.slots.replaceChildren(none);
    return;
  }
  const byDay = new Map();
  for (const slot of slots) {
    if (!byDay.has(slot.weekday)) byDay.set(slot.weekday, []);
    byDay.get(slot.weekday).push(slot);
  }
  const parts = [];
  for (const [weekday, items] of byDay) {
    const title = document.createElement("h4");
    title.className = "weekday";
    title.textContent = WEEKDAYS[weekday];
    parts.push(title, ...items.map(renderSlot));
  }
  el.slots.replaceChildren(...parts);
}

async function loadSlots() {
  const personId = el.slotPerson.value;
  if (!personId) return;
  try {
    renderSlots(await api(`/api/weekly-slots?person_id=${encodeURIComponent(personId)}`));
    clearError();
  } catch (err) {
    handle(err);
  }
}

async function onSlotSubmit(event) {
  event.preventDefault();
  const personIds = el.slotPeopleRow.hidden ? [meId] : checkedValues(el.slotPeople);
  const weekdays = checkedValues(el.slotWeekdays);
  if (personIds.length === 0) {
    showError("Scegli per chi è l'impegno.");
    return;
  }
  if (weekdays.length === 0) {
    showError("Scegli almeno un giorno.");
    return;
  }
  const body = { label: el.slotLabel.value.trim() };
  if (el.slotLocation.value.trim()) body.location = el.slotLocation.value.trim();
  if (el.slotStart.value) body.start_time = el.slotStart.value;
  if (el.slotEnd.value) body.end_time = el.slotEnd.value;
  // Un impegno per persona e per giorno: "da lunedi' a venerdi' per Sofia e
  // Giorgia" sono dieci righe, create con un solo tocco.
  const bodies = personIds.flatMap((personId) =>
    weekdays.map((weekday) => ({
      ...body,
      weekday,
      ...(personId === meId ? {} : { person_id: personId }),
    }))
  );

  await whileBusy(submitButton(el.slotForm), "Salvataggio…", async () => {
    try {
      await postEach("/api/weekly-slots", bodies);
      el.slotForm.reset();
      el.slotPeople.replaceChildren();
      populateSlotPeople();
      clearError();
      await loadSlots();
    } catch (err) {
      if (err.saved) await loadSlots();
      handle(err);
    }
  });
}

async function removeSlot(slot) {
  if (!confirm(`Eliminare l'impegno fisso "${slot.label}"?`)) return;
  try {
    await api(`/api/weekly-slots/${slot.id}`, { method: "DELETE" });
    clearError();
    await loadSlots();
  } catch (err) {
    handle(err);
  }
}

// --- Azioni sui compiti ----------------------------------------------------

/** claim / unclaim / done: gli endpoint esistono dalla Fase 1, qui si collegano. */
async function taskAction(btn, task, azione) {
  await whileBusy(btn, "Attendi…", async () => {
    try {
      await api(`/api/tasks/${task.id}/${azione}`, { method: "POST" });
      clearError();
    } catch (err) {
      // Il 409 ("se n'e' gia' preso carico qualcun altro") non e' un guasto:
      // si mostra il messaggio del server e si ricarica, cosi' si vede chi.
      handle(err);
    }
    if (meId !== null) await loadBoard();
  });
}

async function removeTask(btn, task) {
  if (!confirm(`Eliminare il compito "${task.title}"?`)) return;
  await whileBusy(btn, "Eliminazione…", async () => {
    try {
      await api(`/api/tasks/${task.id}`, { method: "DELETE" });
      clearError();
    } catch (err) {
      // Un 404 vuol dire che qualcun altro l'ha appena eliminato: si ricarica.
      handle(err);
    }
    if (meId !== null) await loadBoard();
  });
}

async function onTaskSubmit(event) {
  event.preventDefault();
  if (el.taskRecurring.checked) {
    await createRecurringTasks();
    return;
  }
  const body = {
    title: el.taskTitle.value.trim(),
    due_at: toIso(el.taskDue.value),
  };
  // Vuoto = nessuna notifica. Se c'e' ma segue la scadenza, il backend
  // risponde 422 e il suo messaggio finisce nella riga di errore: la regola
  // sta in un posto solo.
  if (el.taskRemind.value) body.remind_at = toIso(el.taskRemind.value);

  // Ogni POST manda subito una push a tutti: il bottone resta bloccato finche'
  // non torna, cosi' un secondo tocco non crea (e notifica) un doppione.
  await whileBusy(submitButton(el.taskForm), "Salvataggio…", async () => {
    try {
      await api("/api/tasks", { method: "POST", body });
      el.taskForm.reset();
      clearError();
      await loadBoard();
    } catch (err) {
      handle(err);
    }
  });
}

// --- Compiti ricorrenti (tab "Tutti") ----------------------------------------

/** "Si ripete ogni settimana": al posto di data e ora compaiono i giorni e un orario. */
function updateTaskMode() {
  const recurring = el.taskRecurring.checked;
  el.taskDueRow.hidden = recurring;
  el.taskRemindRow.hidden = recurring;
  el.taskWeekdaysRow.hidden = !recurring;
  el.taskDueTimeRow.hidden = !recurring;
  el.taskRemindTimeRow.hidden = !recurring;
  // Un campo obbligatorio ma nascosto bloccherebbe l'invio senza dire perche'.
  el.taskDue.required = !recurring;
  el.taskDueTime.required = recurring;
}

/** Un modello per ogni giorno spuntato, e basta: il compito del giorno lo crea
 *  il server (se e' oggi e l'ora non e' passata, entro mezzo minuto, ma non
 *  prima delle 7). Crearlo anche qui farebbe un doppione, con due notifiche. */
async function createRecurringTasks() {
  const weekdays = checkedValues(el.taskWeekdays);
  if (weekdays.length === 0) {
    showError("Scegli almeno un giorno.");
    return;
  }
  const body = { title: el.taskTitle.value.trim(), due_time: el.taskDueTime.value };
  // Come per i compiti: un promemoria dopo l'ora del compito lo rifiuta il backend (422).
  if (el.taskRemindTime.value) body.remind_time = el.taskRemindTime.value;
  const bodies = weekdays.map((weekday) => ({ ...body, weekday }));

  await whileBusy(submitButton(el.taskForm), "Salvataggio…", async () => {
    try {
      await postEach("/api/recurring-tasks", bodies);
      el.taskForm.reset();
      updateTaskMode();
      clearError();
      await loadRecurringTasks();
    } catch (err) {
      if (err.saved) await loadRecurringTasks();
      handle(err);
    }
  });
}

async function loadRecurringTasks() {
  try {
    recurringTasks = await api("/api/recurring-tasks");
  } catch (err) {
    handle(err);
    return;
  }
  renderRecurringTasks();
}

/** Solo in "Tutti", e solo se ce n'e' qualcuno: un elenco vuoto sarebbe rumore. */
function updateRecurringVisibility() {
  el.recurringBlock.hidden = activeTab !== "all" || recurringTasks.length === 0;
}

/** Un modello per riga, nell'ordine del server (giorno e ora). Solo "Elimina":
 *  per cambiare giorno o ora si cancella e si ricrea. */
function renderRecurringTasks() {
  el.recurringSummary.textContent = `Compiti ricorrenti (${recurringTasks.length})`;
  el.recurringTasks.replaceChildren(
    ...recurringTasks.map((template) => {
      const li = document.createElement("li");
      const main = document.createElement("div");
      main.className = "task-main";
      const title = document.createElement("strong");
      title.className = "task-title";
      title.textContent = template.title;
      const when = document.createElement("div");
      when.className = "task-due muted";
      when.textContent = `Ogni ${WEEKDAYS[template.weekday].toLowerCase()}, entro le ${fmtTime(template.due_time)}`;
      if (template.remind_time !== null) {
        when.textContent += ` · promemoria alle ${fmtTime(template.remind_time)}`;
      }
      main.append(title, when);

      // Fiducia familiare, come sui compiti: chiunque lo cancella.
      const actions = document.createElement("div");
      actions.className = "actions";
      actions.append(button("Elimina", (e) => removeRecurringTask(e.currentTarget, template), "button-danger"));
      li.append(main, actions);
      return li;
    })
  );
  updateRecurringVisibility();
}

async function removeRecurringTask(btn, template) {
  const day = WEEKDAYS[template.weekday].toLowerCase();
  if (!confirm(`Smettere di ripetere "${template.title}" ogni ${day}? I compiti già creati restano.`)) return;
  await whileBusy(btn, "Eliminazione…", async () => {
    try {
      await api(`/api/recurring-tasks/${template.id}`, { method: "DELETE" });
      clearError();
    } catch (err) {
      // Un 404 vuol dire che qualcun altro l'ha appena eliminato: si ricarica.
      handle(err);
    }
    if (meId !== null) await loadRecurringTasks();
  });
}

// --- Case: prenotazioni e cambusa (tab "Case") -------------------------------
// Le date sono giorni ("2026-10-03"): si costruiscono e si leggono in ora
// locale, senza passare da toISOString (darebbe il giorno UTC, sbagliato di
// sera). end_date e' l'ultimo giorno incluso.

function parseDay(value) {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function dayValue(date) {
  const p = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
}

function today() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d;
}

function startOfMonth(date) {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function addMonths(date, months) {
  return new Date(date.getFullYear(), date.getMonth() + months, 1);
}

function fmtDay(value) {
  return parseDay(value).toLocaleDateString("it-IT", { day: "numeric", month: "short" });
}

/** "3–10 ott 2026", "28 lug – 3 ago 2026", "3 ott 2026". */
function fmtPeriod(start, end) {
  const a = parseDay(start);
  const b = parseDay(end);
  const year = ` ${b.getFullYear()}`;
  if (start === end) return `${fmtDay(start)}${year}`;
  if (a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear()) {
    return `${a.getDate()}–${fmtDay(end)}${year}`;
  }
  return `${fmtDay(start)} – ${fmtDay(end)}${year}`;
}

/** Una prenotazione copre il giorno? Entrambi gli estremi inclusi. */
function covers(booking, dayIso) {
  return booking.start_date <= dayIso && dayIso <= booking.end_date;
}

function participantsOf(booking) {
  return booking.participant_ids.map((id) => peopleById.get(id) || { id, name: `#${id}` });
}

function houseName(id) {
  const house = housesById.get(id);
  return house ? house.name : `#${id}`;
}

function amHouseOwner() {
  const me = peopleById.get(meId);
  return me !== undefined && me.is_house_owner === true;
}

/** Le prenotazioni della casa scelta (tutte, se nessuna). */
function bookingsForHouse() {
  if (selectedHouseId === null) return allBookings;
  return allBookings.filter((b) => b.house_id === selectedHouseId);
}

/** Entrando nella tab: case (una volta), poi prenotazioni e cambusa. */
async function loadHousesSection() {
  if (monthCursor === null) monthCursor = startOfMonth(today());
  try {
    if (houses.length === 0) {
      houses = await api("/api/houses");
      housesById = new Map(houses.map((h) => [h.id, h]));
      el.housesEmpty.hidden = houses.length > 0;
    }
    populateHouseSelect();
    populateBookingHouseSelect();
    renderBookingPeople();
    clearError();
  } catch (err) {
    handle(err);
    return;
  }
  await loadBookings();
  if (houseSubtab === "pantry") await loadProducts();
  renderHousesSection();
}

/** Un anno indietro e uno avanti, tutte le case: una fetch, poi si filtra qui. */
async function loadBookings() {
  const base = startOfMonth(today());
  const from = dayValue(addMonths(base, -MONTHS_SPAN));
  const to = dayValue(new Date(addMonths(base, MONTHS_SPAN + 1) - 1));
  try {
    allBookings = await api(`/api/bookings?from=${from}&to=${to}`);
    clearError();
  } catch (err) {
    handle(err);
    return;
  }
  renderHousesSection();
}

/** "Tutte le case" esiste solo nell'elenco: calendario e cambusa sono di una casa sola. */
function populateHouseSelect() {
  const allAllowed = houseSubtab === "bookings" && bookingsView === "list";
  const option = (value, text) => {
    const o = document.createElement("option");
    o.value = value === null ? "" : String(value);
    o.textContent = text;
    return o;
  };
  el.houseSelect.replaceChildren(
    ...(allAllowed ? [option(null, "Tutte le case")] : []),
    ...houses.map((h) => option(h.id, h.name))
  );
  if (selectedHouseId === null && !allAllowed && houses.length > 0) selectedHouseId = houses[0].id;
  el.houseSelect.value = selectedHouseId === null ? "" : String(selectedHouseId);
}

function renderHousesSection() {
  el.subtabBookings.classList.toggle("active", houseSubtab === "bookings");
  el.subtabPantry.classList.toggle("active", houseSubtab === "pantry");
  el.subtabBookings.setAttribute("aria-selected", String(houseSubtab === "bookings"));
  el.subtabPantry.setAttribute("aria-selected", String(houseSubtab === "pantry"));
  el.bookingsPanel.hidden = houseSubtab !== "bookings";
  el.pantryPanel.hidden = houseSubtab !== "pantry";
  if (houseSubtab === "bookings") {
    el.viewCalendar.classList.toggle("active", bookingsView === "calendar");
    el.viewList.classList.toggle("active", bookingsView === "list");
    el.viewCalendar.setAttribute("aria-pressed", String(bookingsView === "calendar"));
    el.viewList.setAttribute("aria-pressed", String(bookingsView === "list"));
    el.bookingCalendar.hidden = bookingsView !== "calendar";
    el.bookingList.hidden = bookingsView !== "list";
    if (bookingsView === "calendar") renderMonth();
    else renderBookingList();
  } else {
    renderProducts();
  }
}

/** Griglia del mese: sette colonne da lunedi', un'etichetta per prenotazione in ogni giorno coperto. */
function renderMonth() {
  const first = monthCursor;
  const last = new Date(addMonths(first, 1) - 1);
  const base = startOfMonth(today());
  el.monthPrev.disabled = first <= addMonths(base, -MONTHS_SPAN);
  el.monthNext.disabled = first >= addMonths(base, MONTHS_SPAN);
  el.monthTitle.textContent = first.toLocaleDateString("it-IT", { month: "long", year: "numeric" });

  const bookings = bookingsForHouse();
  const todayIso = dayValue(today());
  const cells = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"].map((name) => {
    const head = document.createElement("div");
    head.className = "month-weekday";
    head.textContent = name;
    return head;
  });
  const offset = (first.getDay() + 6) % 7;
  for (let i = 0; i < offset; i++) {
    const blank = document.createElement("div");
    blank.className = "day-cell empty";
    cells.push(blank);
  }
  for (let day = 1; day <= last.getDate(); day++) {
    const iso = dayValue(new Date(first.getFullYear(), first.getMonth(), day));
    const cell = document.createElement("div");
    cell.className = "day-cell";
    cell.setAttribute("role", "gridcell");
    if (iso === todayIso) cell.classList.add("today");
    if (iso < todayIso) cell.classList.add("past");
    const num = document.createElement("span");
    num.className = "day-num";
    num.textContent = String(day);
    cell.append(num);
    for (const booking of bookings.filter((b) => covers(b, iso))) {
      cell.append(dayBadge(booking));
    }
    cells.push(cell);
  }
  el.monthGrid.replaceChildren(...cells);

  // Sotto la griglia, le stesse prenotazioni per esteso: e' qui che si
  // modificano e si cancellano (un'etichetta nel giorno e' troppo piccola).
  const inMonth = bookings.filter(
    (b) => b.start_date <= dayValue(last) && b.end_date >= dayValue(first)
  );
  const title = document.createElement("h4");
  title.textContent = inMonth.length === 0 ? "Nessuna prenotazione questo mese." : "In questo mese";
  el.monthList.replaceChildren(title, ...inMonth.map((b) => renderBooking(b, false)));
}

/** "Nonno, Nonna" oppure "Mamma +3"; con la stella se prioritaria. */
function dayBadge(booking) {
  const people = participantsOf(booking);
  const names = people.map((p) => p.name);
  const label = names.length <= 2 ? names.join(", ") : `${names[0]} +${names.length - 1}`;
  const badge = document.createElement("span");
  badge.className = booking.is_priority ? "day-badge priority" : "day-badge";
  if (people[0] && people[0].color) badge.style.setProperty("--person-color", people[0].color);
  badge.textContent = booking.is_priority ? `★ ${label}` : label;
  badge.title = `${names.join(", ")} · ${fmtPeriod(booking.start_date, booking.end_date)}`;
  return badge;
}

/** Elenco cronologico da oggi in poi, di tutte le case o di una. */
function renderBookingList() {
  const todayIso = dayValue(today());
  const upcoming = bookingsForHouse().filter((b) => b.end_date >= todayIso);
  if (upcoming.length === 0) {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "Nessuna prenotazione in programma.";
    el.bookingList.replaceChildren(none);
    return;
  }
  el.bookingList.replaceChildren(...upcoming.map((b) => renderBooking(b, selectedHouseId === null)));
}

/** Una prenotazione per esteso, con Modifica/Elimina solo se l'ho inserita io. */
function renderBooking(booking, showHouse) {
  const card = document.createElement("article");
  card.className = booking.is_priority ? "booking priority" : "booking";

  const head = document.createElement("div");
  head.className = "booking-head";
  const period = document.createElement("strong");
  period.className = "booking-period";
  period.textContent = fmtPeriod(booking.start_date, booking.end_date);
  head.append(period);
  if (showHouse) {
    const house = document.createElement("span");
    house.className = "booking-house";
    house.textContent = houseName(booking.house_id);
    head.append(house);
  }
  if (booking.is_priority) {
    const tag = document.createElement("span");
    tag.className = "tag tag-variation";
    tag.textContent = "★ prioritaria";
    head.append(tag);
  }
  card.append(head);

  const people = document.createElement("div");
  people.className = "booking-people";
  for (const person of participantsOf(booking)) {
    const chip = document.createElement("span");
    chip.className = "person-chip";
    if (person.color) chip.style.setProperty("--person-color", person.color);
    const dot = document.createElement("span");
    dot.className = "dot";
    if (person.color) dot.style.backgroundColor = person.color;
    chip.append(dot, person.id === meId ? "Io" : person.name);
    people.append(chip);
  }
  card.append(people);

  if (booking.note) {
    const note = document.createElement("p");
    note.className = "booking-note";
    note.textContent = booking.note;
    card.append(note);
  }
  if (booking.created_by_id !== meId) {
    const by = peopleById.get(booking.created_by_id);
    const line = document.createElement("p");
    line.className = "booking-by muted";
    line.textContent = `inserita da ${by ? by.name : `#${booking.created_by_id}`}`;
    card.append(line);
  } else {
    const actions = document.createElement("div");
    actions.className = "actions";
    actions.append(button("Modifica", () => startBookingEdit(booking)));
    actions.append(button("Elimina", () => removeBooking(booking), "button-danger"));
    card.append(actions);
  }
  return card;
}

// Form di prenotazione.

function populateBookingHouseSelect() {
  const current = el.bookingHouse.value;
  el.bookingHouse.replaceChildren(
    ...houses.map((h) => {
      const o = document.createElement("option");
      o.value = String(h.id);
      o.textContent = h.name;
      return o;
    })
  );
  el.bookingHouse.value = current;
  if (el.bookingHouse.value === "" && selectedHouseId !== null) {
    el.bookingHouse.value = String(selectedHouseId);
  }
}

/** Una checkbox per persona attiva (la board ha solo quelle), Sofia e Giorgia comprese:
 *  nelle prenotazioni chiunque le aggiunge, a differenza di voci e programma fisso. */
function renderBookingPeople(checkedIds = new Set([meId])) {
  const people = board === null ? [] : board.people.map((row) => row.person);
  el.bookingPeople.replaceChildren(
    ...people.map((person) => {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = String(person.id);
      box.checked = checkedIds.has(person.id);
      box.addEventListener("change", updatePriorityRow);
      label.append(box, person.id === meId ? "Io" : person.name);
      return label;
    })
  );
  updatePriorityRow();
}

function checkedParticipantIds() {
  return [...el.bookingPeople.querySelectorAll("input:checked")].map((box) => Number(box.value));
}

/** La casella "prioritaria" compare solo se un proprietario e' tra me o chi va: la regola e' del server, qui si evita un 403. */
function updatePriorityRow() {
  const eligible =
    amHouseOwner() ||
    checkedParticipantIds().some((id) => (peopleById.get(id) || {}).is_house_owner === true);
  el.bookingPriorityRow.hidden = !eligible;
  if (!eligible) el.bookingPriority.checked = false;
}

function resetBookingForm() {
  el.bookingForm.reset();
  el.bookingId.value = "";
  el.bookingFormTitle.textContent = "Nuova prenotazione";
  el.bookingEditor.querySelector("summary").textContent = "Aggiungi prenotazione";
  el.bookingCancel.hidden = true;
  populateBookingHouseSelect();
  renderBookingPeople();
}

function startBookingEdit(booking) {
  el.bookingId.value = String(booking.id);
  populateBookingHouseSelect();
  el.bookingHouse.value = String(booking.house_id);
  el.bookingStart.value = booking.start_date;
  el.bookingEnd.value = booking.end_date;
  el.bookingNote.value = booking.note || "";
  renderBookingPeople(new Set(booking.participant_ids));
  el.bookingPriority.checked = booking.is_priority;
  el.bookingFormTitle.textContent = "Modifica prenotazione";
  el.bookingEditor.querySelector("summary").textContent = "Modifica prenotazione";
  el.bookingCancel.hidden = false;
  el.bookingEditor.open = true;
  el.bookingEditor.scrollIntoView({ block: "start" });
  el.bookingStart.focus();
}

async function onBookingSubmit(event) {
  event.preventDefault();
  const id = el.bookingId.value;
  const body = {
    house_id: Number(el.bookingHouse.value),
    start_date: el.bookingStart.value,
    end_date: el.bookingEnd.value,
    participant_ids: checkedParticipantIds(),
    is_priority: el.bookingPriority.checked,
  };
  // In modifica "" toglie la nota; in creazione la si omette e basta.
  const note = el.bookingNote.value.trim();
  if (note || id) body.note = note;

  await whileBusy(submitButton(el.bookingForm), "Salvataggio…", async () => {
    try {
      const saved = id
        ? await api(`/api/bookings/${id}`, { method: "PATCH", body })
        : await api("/api/bookings", { method: "POST", body });
      resetBookingForm();
      el.bookingEditor.open = false;
      clearError();
      await loadBookings();
      showPriorityWarning(saved);
    } catch (err) {
      handle(err);
    }
  });
}

/** Ho appena prenotato sopra una prioritaria dei proprietari? Lo stesso avviso arriva via push, ma qui e' subito sotto gli occhi. */
function showPriorityWarning(saved) {
  el.bookingWarning.hidden = true;
  if (saved.is_priority) return;
  const over = allBookings.filter(
    (b) =>
      b.id !== saved.id &&
      b.is_priority &&
      b.house_id === saved.house_id &&
      b.start_date <= saved.end_date &&
      b.end_date >= saved.start_date
  );
  if (over.length === 0) return;
  const first = over[0];
  const names = participantsOf(first).map((p) => p.name).join(" e ");
  el.bookingWarning.textContent =
    `Attenzione: a ${houseName(first.house_id)} c’è già una prenotazione prioritaria di ${names} ` +
    `(${fmtPeriod(first.start_date, first.end_date)}), sovrapposta alla tua. La tua resta valida: mettetevi d’accordo.`;
  el.bookingWarning.hidden = false;
}

async function removeBooking(booking) {
  if (!confirm(`Eliminare la prenotazione ${fmtPeriod(booking.start_date, booking.end_date)}?`)) return;
  try {
    await api(`/api/bookings/${booking.id}`, { method: "DELETE" });
    if (el.bookingId.value === String(booking.id)) resetBookingForm();
    clearError();
    await loadBookings();
  } catch (err) {
    handle(err);
  }
}

// Cambusa.

async function loadProducts() {
  if (selectedHouseId === null) return;
  try {
    products = await api(`/api/houses/${selectedHouseId}/products`);
    clearError();
  } catch (err) {
    handle(err);
    return;
  }
  renderProducts();
}

function fmtUpdated(product) {
  const who = product.updated_by_id === null ? null : peopleById.get(product.updated_by_id);
  const when = new Date(product.updated_at).toLocaleDateString("it-IT", {
    timeZone: TZ, day: "numeric", month: "short",
  });
  return who ? `${who.name} · ${when}` : when;
}

/** Ogni prodotto: check, nome, chi l'ha toccato per ultimo, Rinomina ed Elimina. Tutti possono tutto. */
function renderProducts() {
  if (products.length === 0) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "La lista e' vuota: aggiungi quello che serve in questa casa.";
    el.products.replaceChildren(li);
    return;
  }
  el.products.replaceChildren(
    ...products.map((product) => {
      const li = document.createElement("li");
      const main = document.createElement("label");
      main.className = product.is_checked ? "product-main checked" : "product-main";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = product.is_checked;
      box.addEventListener("change", () => patchProduct(product, { is_checked: box.checked }));
      const text = document.createElement("span");
      const name = document.createElement("span");
      name.className = "product-name";
      name.textContent = product.name;
      const meta = document.createElement("span");
      meta.className = "product-meta";
      meta.textContent = fmtUpdated(product);
      text.append(name, meta);
      main.append(box, text);
      li.append(main);

      const actions = document.createElement("div");
      actions.className = "product-actions";
      actions.append(button("Rinomina", () => startRename(li, product)));
      actions.append(button("Elimina", () => removeProduct(product), "button-danger"));
      li.append(actions);
      return li;
    })
  );
}

/** Il nome diventa un campo di testo con Salva e Annulla, nella stessa riga. */
function startRename(li, product) {
  const form = document.createElement("form");
  form.className = "product-rename";
  const input = document.createElement("input");
  input.type = "text";
  input.maxLength = 80;
  input.required = true;
  input.value = product.name;
  input.setAttribute("aria-label", "Nuovo nome");
  form.append(
    input,
    button("Salva", () => form.requestSubmit(), "button-primary"),
    button("Annulla", renderProducts)
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    patchProduct(product, { name: input.value.trim() });
  });
  li.replaceChildren(form);
  input.focus();
  input.select();
}

async function patchProduct(product, body) {
  try {
    await api(`/api/houses/${product.house_id}/products/${product.id}`, { method: "PATCH", body });
    clearError();
  } catch (err) {
    handle(err);
  }
  await loadProducts();
}

async function removeProduct(product) {
  if (!confirm(`Togliere "${product.name}" dalla lista?`)) return;
  try {
    await api(`/api/houses/${product.house_id}/products/${product.id}`, { method: "DELETE" });
    clearError();
  } catch (err) {
    handle(err);
  }
  await loadProducts();
}

async function onProductSubmit(event) {
  event.preventDefault();
  if (selectedHouseId === null) return;
  await whileBusy(submitButton(el.productForm), "Salvataggio…", async () => {
    try {
      await api(`/api/houses/${selectedHouseId}/products`, {
        method: "POST",
        body: { name: el.productName.value.trim() },
      });
      el.productForm.reset();
      clearError();
    } catch (err) {
      handle(err);
    }
    await loadProducts();
  });
  el.productName.focus();
}

// Controlli della sezione.

function onHouseChange() {
  selectedHouseId = el.houseSelect.value === "" ? null : Number(el.houseSelect.value);
  if (el.bookingId.value === "" && selectedHouseId !== null) {
    el.bookingHouse.value = String(selectedHouseId);
  }
  if (houseSubtab === "pantry") loadProducts();
  else renderHousesSection();
}

function setHouseSubtab(subtab) {
  houseSubtab = subtab;
  populateHouseSelect();
  if (subtab === "pantry") loadProducts();
  renderHousesSection();
}

function setBookingsView(view) {
  bookingsView = view;
  try {
    localStorage.setItem(BOOKINGS_VIEW_KEY, view);
  } catch {
    // Vista non ricordata: pazienza.
  }
  populateHouseSelect();
  renderHousesSection();
}

function moveMonth(delta) {
  monthCursor = addMonths(monthCursor, delta);
  renderMonth();
}

// --- Notifiche push --------------------------------------------------------

/** Su http://192.168.x.x (niente contesto sicuro) il service worker non esiste. */
function pushSupported() {
  return (
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

/** Da base64url, come la manda il server, ai byte che vuole pushManager.subscribe. */
function applicationServerKey(base64) {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const raw = atob((base64 + padding).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

function showPushControls() {
  const possibili = pushSupported();
  const attive = possibili && Notification.permission === "granted";
  // "denied" non si recupera da JavaScript: il bottone sparisce e basta,
  // il permesso si riattiva dalle impostazioni del telefono.
  const chiedibili = possibili && Notification.permission === "default";

  el.enablePush.hidden = !chiedibili;
  el.pushState.hidden = !attive;
  el.testPush.hidden = !attive;
}

/** Registra il service worker e manda al server dove trovare questo telefono. */
async function registerPush() {
  const { public_key } = await api("/api/push/key");
  const registration = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: applicationServerKey(public_key),
  });
  await api("/api/push/subscribe", { method: "POST", body: subscription.toJSON() });
}

/** All'avvio: se il permesso c'e' gia', riallinea la sottoscrizione in silenzio. */
async function syncPush() {
  if (pushSupported() && Notification.permission === "granted") {
    try {
      await registerPush();
    } catch {
      // Server senza chiavi VAPID, o rete assente: non e' il momento di
      // disturbare. Il bottone "Prova" dira' cosa non va, se serve.
    }
  }
  showPushControls();
}

async function onEnablePush() {
  try {
    // Su iOS il permesso si chiede solo da un gesto dell'utente: e' il motivo
    // per cui questo sta dietro a un bottone e non nel boot.
    const permesso = await Notification.requestPermission();
    if (permesso !== "granted") {
      showError("Notifiche non consentite. Si possono riattivare dalle impostazioni del telefono.");
    } else {
      await registerPush();
      clearError();
    }
  } catch (err) {
    handle(err);
  }
  showPushControls();
}

async function onTestPush() {
  try {
    await api("/api/push/test", { method: "POST" });
    clearError();
  } catch (err) {
    // Se il push service rifiuta, il motivo vero arriva da qui.
    handle(err);
  }
}

// --- Identita' -------------------------------------------------------------

/** Un 401 vale sempre "questo telefono non e' piu' autorizzato": si ricomincia dalla chiave. */
function handle(err) {
  if (err instanceof Unauthorized) {
    forgetToken("Questo telefono non e' piu' autorizzato. Chiedi una chiave nuova a Luca.");
    return;
  }
  showError(err.message);
}

function showKeyPage(message) {
  el.app.hidden = true;
  el.keyPage.hidden = false;
  // navigator.standalone e' undefined fuori da iOS: l'avviso compare solo li'.
  el.standaloneHint.hidden = navigator.standalone !== false;
  if (message) {
    el.keyError.textContent = message;
    el.keyError.hidden = false;
  } else {
    el.keyError.hidden = true;
  }
  el.key.focus();
}

function forgetToken(message) {
  token = null;
  meId = null;
  localStorage.removeItem(TOKEN_KEY);
  showKeyPage(message);
}

async function enter(person) {
  meId = person.id;
  el.me.textContent = person.name;
  el.keyPage.hidden = true;
  el.app.hidden = false;
  clearError();
  await loadBoard();
  await loadSlots();
  await loadAllSlots();
  await loadRecurringTasks();
  // Il tap su una notifica delle case apre "/#case": si atterra direttamente li'.
  if (location.hash === "#case") setTab("houses");
  await syncPush();
}

async function onRedeem(event) {
  event.preventDefault();
  const key = el.key.value.trim();
  if (!key) return;

  try {
    const res = await fetch("/api/auth/redeem", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    });
    if (!res.ok) {
      el.keyError.textContent = await errorMessage(res);
      el.keyError.hidden = false;
      el.key.select();
      return;
    }
    const data = await res.json();
    token = data.token;
    localStorage.setItem(TOKEN_KEY, token);
    el.key.value = "";
    el.keyError.hidden = true;
    await enter(data.person);
  } catch (err) {
    el.keyError.textContent = err.message;
    el.keyError.hidden = false;
  }
}

async function boot() {
  token = localStorage.getItem(TOKEN_KEY);
  if (!token) {
    showKeyPage(null);
    return;
  }
  try {
    await enter(await api("/api/auth/me"));
  } catch (err) {
    if (err instanceof Unauthorized) {
      forgetToken("Questo telefono non e' piu' autorizzato. Chiedi una chiave nuova a Luca.");
    } else {
      // Server irraggiungibile: il token resta, si riprova al prossimo giro.
      showKeyPage(err.message);
    }
  }
}

el.keyForm.addEventListener("submit", onRedeem);
el.form.addEventListener("submit", onSubmit);
el.taskForm.addEventListener("submit", onTaskSubmit);
el.taskRecurring.addEventListener("change", updateTaskMode);
// Il browser puo' ripristinare la casella spuntata ricaricando la pagina.
updateTaskMode();
el.cancel.addEventListener("click", resetForm);
el.refresh.addEventListener("click", loadBoard);
el.tabAll.addEventListener("click", () => setTab("all"));
el.tabMine.addEventListener("click", () => setTab("mine"));
el.tabHouses.addEventListener("click", () => setTab("houses"));

// La barra resta in basso: cambiando vista si torna al suo contenuto iniziale.
// Le frecce offrono la stessa navigazione a chi usa una tastiera.
const viewTabs = [el.tabAll, el.tabMine, el.tabHouses];
el.tabMine.tabIndex = -1;
el.tabHouses.tabIndex = -1;
for (const tab of viewTabs) {
  tab.addEventListener("click", () => {
    for (const item of viewTabs) item.tabIndex = item === tab ? 0 : -1;
    window.scrollTo({ top: 0, behavior: "instant" });
  });
  tab.addEventListener("keydown", (event) => {
    let target;
    const index = viewTabs.indexOf(tab);
    if (event.key === "ArrowLeft") {
      target = viewTabs[(index + viewTabs.length - 1) % viewTabs.length];
    } else if (event.key === "ArrowRight") {
      target = viewTabs[(index + 1) % viewTabs.length];
    } else if (event.key === "Home") {
      target = viewTabs[0];
    } else if (event.key === "End") {
      target = viewTabs[viewTabs.length - 1];
    }
    if (!target) return;
    event.preventDefault();
    target.focus();
    target.click();
  });
}

el.dismissVariation.addEventListener("click", onDismissVariation);
el.slotPerson.addEventListener("change", () => {
  el.slotForm.hidden = !canCreateFor(Number(el.slotPerson.value));
  // Il "Per chi" del form riparte dalla persona appena scelta.
  el.slotPeople.replaceChildren();
  populateSlotPeople();
  loadSlots();
});
el.slotForm.addEventListener("submit", onSlotSubmit);
renderWeekdayPicker(el.slotWeekdays);
renderWeekdayPicker(el.taskWeekdays);
el.enablePush.addEventListener("click", onEnablePush);
el.testPush.addEventListener("click", onTestPush);

// Case.
try {
  const saved = localStorage.getItem(BOOKINGS_VIEW_KEY);
  if (saved === "calendar" || saved === "list") bookingsView = saved;
} catch {
  // localStorage assente: resta il calendario.
}
el.houseSelect.addEventListener("change", onHouseChange);
el.subtabBookings.addEventListener("click", () => setHouseSubtab("bookings"));
el.subtabPantry.addEventListener("click", () => setHouseSubtab("pantry"));
el.viewCalendar.addEventListener("click", () => setBookingsView("calendar"));
el.viewList.addEventListener("click", () => setBookingsView("list"));
el.monthPrev.addEventListener("click", () => moveMonth(-1));
el.monthNext.addEventListener("click", () => moveMonth(1));
el.bookingForm.addEventListener("submit", onBookingSubmit);
el.bookingCancel.addEventListener("click", resetBookingForm);
el.productForm.addEventListener("submit", onProductSubmit);

// Il giro periodico aggiorna cio' che si sta guardando: la board, e nella
// tab "Case" anche le prenotazioni (qualcun altro puo' averne aggiunta una).
function refreshVisible() {
  if (document.hidden || meId === null) return;
  loadBoard();
  if (activeTab === "houses") loadBookings();
}
document.addEventListener("visibilitychange", refreshVisible);
setInterval(refreshVisible, REFRESH_MS);

boot();
