"use strict";

// Service worker: esiste solo per le notifiche push (Fase 4).
//
// Niente cache degli asset, di proposito: non serve a questa fase ed e' la
// causa numero uno di "ho aggiornato ma vedo la versione vecchia". Semmai in
// Fase 7. Il payload lo costruisce app/reminders.py; vedi docs/notifiche.md.

const FALLBACK = {
  title: "Dashboard Famiglia",
  body: "C'e' un aggiornamento: apri l'app.",
  url: "/",
};

/** Il payload arriva cifrato dal nostro server, ma non fidarsi costa una riga. */
function readPayload(event) {
  if (!event.data) return FALLBACK;
  try {
    const data = event.data.json();
    return {
      title: data.title || FALLBACK.title,
      body: data.body || "",
      url: data.url || "/",
      tag: data.tag,
    };
  } catch {
    return FALLBACK;
  }
}

// Su iOS una push ricevuta senza mostrare nulla puo' far revocare il permesso
// all'app: qui si mostra sempre qualcosa, anche se il payload e' illeggibile.
self.addEventListener("push", (event) => {
  const payload = readPayload(event);
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      tag: payload.tag,
      data: { url: payload.url },
    })
  );
});

// Tap sulla notifica: se l'app e' gia' aperta la si porta davanti invece di
// aprire una seconda finestra.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";

  event.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((windows) => {
        for (const client of windows) {
          if ("focus" in client) return client.focus();
        }
        return self.clients.openWindow(url);
      })
  );
});
