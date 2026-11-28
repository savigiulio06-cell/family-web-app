#!/usr/bin/env bash
# Deploy di una nuova versione — Fase 5, vedi docs/deploy.md.
#
# Gira come utente `famiglia`, dal VPS:   /opt/famiglia/deploy/deploy.sh
# L'unico passaggio privilegiato e' il restart, concesso da una riga in sudoers.
#
# set -e serve piu' del solito qui: senza, una migrazione fallita non
# impedirebbe il restart, e il servizio ripartirebbe su uno schema a meta'.
set -euo pipefail

REPO=${FAMIGLIA_REPO:-/opt/famiglia}
VENV=${FAMIGLIA_VENV:-$REPO/backend/.venv}
NOME=${FAMIGLIA_HOST:-famiglia.example.org}

echo "== 1/6  codice"
git -C "$REPO" pull --ff-only

echo "== 2/6  dipendenze"
"$VENV/bin/pip" install --quiet --requirement "$REPO/backend/requirements.txt"

echo "== 3/6  copia di sicurezza del database"
# Prima di toccare lo schema, sempre: una migrazione sbagliata su SQLite si
# annulla rimettendo il file, ma solo se il file esiste.
"$REPO/deploy/famiglia-backup.sh"

echo "== 4/6  migrazioni"
(cd "$REPO/backend" && "$VENV/bin/alembic" upgrade head)

echo "== 5/6  riavvio"
sudo systemctl restart famiglia

echo "== 6/6  verifica"
# Prima l'applicazione da dentro: dice se il processo e' davvero ripartito.
acceso=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
	if curl -fsS --max-time 5 http://127.0.0.1:8000/health >/dev/null 2>&1; then
		acceso="si"
		break
	fi
	sleep 1
done
if [[ -z "$acceso" ]]; then
	echo "l'applicazione non risponde su 127.0.0.1:8000" >&2
	echo "guarda:  journalctl -u famiglia -n 50 --no-pager" >&2
	exit 1
fi

# Poi tutta la catena da fuori: DNS, Caddy, certificato, proxy.
if ! curl -fsS --max-time 10 "https://$NOME/health" >/dev/null; then
	echo "l'applicazione risponde in locale ma non via https://$NOME" >&2
	echo "guarda:  journalctl -u caddy -n 50 --no-pager" >&2
	exit 1
fi

echo
echo "deploy completato: https://$NOME"
