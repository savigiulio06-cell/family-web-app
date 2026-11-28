# Family Web App (Dashboard Famiglia)

A small, self-hosted Progressive Web App (PWA) that helps one family coordinate
day-to-day life: who is doing what, where they say they are, who is available
for a task, and who has claimed it.

- Backend: Python, FastAPI, SQLAlchemy 2.0, SQLite, Alembic
- Frontend: plain HTML/CSS/JavaScript, no framework, no build step
- Notifications: Web Push (VAPID)
- Automated tests: 179 (pytest)

> The names in the seed data (`Luca`, `Sofia`, `Giorgia`, ...) and the houses
> (`Casa al mare`, ...) are fictional placeholders. The user-facing texts and
> the documentation in `docs/` are written in **Italian**, the language of the
> family the app was built for.

## The problem

Family logistics usually run through a group chat: "who picks up the kids?",
"is anyone home this afternoon?", "who can drive Grandma to the doctor?". The
answers are buried in the scroll, and everyone has to ask.

Dashboard Famiglia replaces that with one shared board:

- **Who is where, and what they are doing.** Each person declares a short
  status ("at the gym", "at work, available anyway"). The location is
  *declared by the person*; the app never tracks anyone's position.
- **Who is available.** The board computes who is free right now from the
  declared entries.
- **Who does what, with reminders.** Anyone can post a task; another person
  *claims* it ("I'll do it"). Unclaimed tasks trigger a reminder before they
  are due, so a request does not silently expire.

## Why a self-hosted PWA

- **Privacy.** Family schedules are personal data. Everything lives in one
  SQLite file on a server the family controls. There is no third-party
  analytics, no account with an external provider, no location tracking.
- **No app store.** A PWA is installed from the browser ("Add to Home Screen")
  and works on the phones people already have. Web Push notifications work on
  iOS 16.4+ for installed PWAs.
- **Small and cheap to run.** One process, one database file, a small VPS.

## Features

All of the following are implemented and covered by tests.

- **Shared board** (`GET /api/board`): a single server-computed view with each
  person's status, current entry, next entries, and open tasks. The client
  mostly renders; polling every 30 seconds keeps it fresh.
- **Entries ("impegni")**: a free-text activity, an optional declared place, an
  optional end time, and an "available anyway" flag. Past/current/future state
  is computed, not stored.
- **Weekly schedule**: recurring weekly slots (e.g. every Monday 08:30), with
  explicit one-off variations when someone deviates from the schedule.
- **Tasks with claim**: create a task, claim it (a second claim gets `409`),
  mark it done.
- **Recurring tasks**: a weekly template; the in-process scheduler generates
  the actual task on the right day, idempotently and never before 07:00 local time.
- **Web Push notifications (VAPID)**: new tasks, claim reminders, and booking
  conflict alerts. A push subscription belongs to the device, so revoking a
  device also silences it.
- **One-time key per device**: no passwords or PINs in daily use (see
  Security below).
- **Delegation**: people who do not use the app themselves (e.g. children) can
  appear on the board; a designated adult enters their entries.
- **Houses, bookings, pantry** ("case", "prenotazioni", "cambusa"): three
  shared family houses with date-based bookings (multiple participants,
  non-exclusive, month calendar and agenda views), a priority flag reserved for
  the house owners that notifies people already booked instead of overriding
  them, and a per-house shopping checklist.

## Architecture

```
Browser (PWA)  --HTTPS-->  Caddy  -->  Uvicorn / FastAPI  -->  SQLite
 index.html                (TLS)       - REST API (/api/*)     (1 file)
 app.js                                - serves frontend/
 sw.js (push)                          - APScheduler (reminders,
                                         recurring tasks)
```

The frontend is served by FastAPI from the same origin as the API, so no CORS
configuration is needed and local development matches production.

```
backend/
  alembic/            database migrations
  app/
    main.py           FastAPI entrypoint, scheduler lifespan
    models.py         SQLAlchemy tables
    schemas.py        request/response models
    auth.py           resolves the caller: device token (or dev header)
    security.py       key/token generation and hashing
    devices.py        CLI: issue one-time keys, list, revoke
    board.py          computation of the shared view
    bookings.py       booking conflict/priority notifications
    permissions.py    who may create/edit what
    push.py           Web Push sending, VAPID key generation
    reminders.py      which reminders to send; recurring task generation
    scheduler.py      periodic job inside the process
    seed.py           fictional family members and houses
    routers/          one module per resource
  tests/              pytest suite
frontend/             static PWA: index.html, app.js, style.css, sw.js, manifest
deploy/               Caddyfile, systemd units/timers, deploy and backup scripts
docs/                 design documentation (in Italian)
PIANO.md              roadmap and design decisions (in Italian)
```

## Run locally

Tested with Python 3.12.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux / macOS

pip install -r requirements.txt
alembic upgrade head            # creates famiglia.db
python -m app.seed              # inserts the fictional family and houses
uvicorn app.main:app --reload
```

- App: <http://127.0.0.1:8000/>
- Health check: <http://127.0.0.1:8000/health>
- Interactive API docs (development only): <http://127.0.0.1:8000/docs>

In development you can act as a person with the `X-Person-Id` header:

```bash
curl -H "X-Person-Id: 1" http://127.0.0.1:8000/api/board
```

Optional: copy `.env.example` to `.env` (repository root) to configure the
database path and Web Push keys. Without VAPID keys, push is simply disabled
and the rest of the app works.

## Tests

```bash
cd backend
pytest
```

The tests use an in-memory SQLite database and a fake clock, never touch
`famiglia.db`, and make no network calls. One test fails if the SQLAlchemy
models and the Alembic migrations diverge.

## Deployment

The target is a small European VPS running Debian, with Caddy in front (automatic
Let's Encrypt certificate), the app under systemd listening only on
`127.0.0.1:8000`, a nightly SQLite snapshot via a systemd timer, and a firewall
open only on ports 22/80/443. Updating is one command (`deploy/deploy.sh`):
pull, install, backup, migrate, restart, verify.

The full step-by-step runbook is in [docs/deploy.md](docs/deploy.md) (Italian).
Hostnames in the repository (`famiglia.example.org`) are placeholders.

## Security

- **Per-device tokens.** An administrator issues a one-time key per person with
  a CLI (`python -m app.devices new`). Redeeming it consumes the key and returns
  a persistent device token. The server stores only SHA-256 hashes of keys and
  tokens. Concurrent redemptions of the same key are resolved atomically (one
  wins, the other gets `409`). Devices can be revoked.
- **Development header disabled in production.** The `X-Person-Id` shortcut
  works only outside `APP_ENV=production`; in production only
  `Authorization: Bearer <token>` is accepted, and `/docs`, `/redoc` and
  `/openapi.json` are not published.
- **No secrets in the repository.** `.env`, `*.db` and VAPID keys are
  git-ignored; `.env.example` contains placeholders only. The database lives
  outside the repository on the server.
- **Hardened service.** The systemd unit uses `NoNewPrivileges`,
  `ProtectSystem=strict`, `ProtectHome` and restricted address families.

This is a small family tool, not a hardened multi-tenant service: it has not
been independently audited.

## How it was built

The project was designed and directed by Giulio (the project owner): the problem
definition, the product scope, and the technical decisions (PWA instead of a
native app, SQLite, one-time device keys, in-process scheduler, non-exclusive
bookings, ...). The code was written with AI coding assistants (Claude Code),
working from his specifications and decisions, and checked with an automated
test suite (179 tests at the time of writing). The decisions and their
rationale are recorded phase by phase in [PIANO.md](PIANO.md) and in `docs/`
(both in Italian).

## Documentation (Italian)

- [PIANO.md](PIANO.md): roadmap and decisions
- [docs/modello-dati.md](docs/modello-dati.md): data model and API
- [docs/accesso.md](docs/accesso.md): access and devices
- [docs/notifiche.md](docs/notifiche.md): push notifications
- [docs/case.md](docs/case.md): houses, bookings, pantry
- [docs/deploy.md](docs/deploy.md): VPS deployment
