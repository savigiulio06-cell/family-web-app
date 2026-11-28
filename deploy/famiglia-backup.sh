#!/usr/bin/env bash
# Snapshot del database — Fase 5, vedi docs/deploy.md.
# Lo esegue ogni notte famiglia-backup.timer, e lo richiama deploy.sh prima di
# ogni migrazione. Gira come utente `famiglia`.
set -euo pipefail

# Indipendente da dove viene lanciato (deploy.sh lo chiama via `sudo -u famiglia`
# da dentro la shell di chi ha fatto ssh, es. /home/utente: cartella che
# `famiglia` non puo' leggere). Da qui in poi solo percorsi assoluti, quindi
# `/` va bene per chiunque.
cd /

DB=${FAMIGLIA_DB:-/var/lib/famiglia/famiglia.db}
DEST=${FAMIGLIA_BACKUP_DIR:-/var/backups/famiglia}
GIORNI=${FAMIGLIA_BACKUP_GIORNI:-14}

if [[ ! -f "$DB" ]]; then
	echo "database non trovato: $DB" >&2
	exit 1
fi

mkdir -p "$DEST"
snapshot="$DEST/famiglia-$(date -u +%Y%m%d-%H%M%S).db"

# `.backup` e' l'unico modo corretto di copiare un SQLite in uso: un `cp`
# mentre una transazione e' aperta produce un file che si apre ma e' incoerente.
sqlite3 "$DB" ".backup '$snapshot'"

# Un backup mai riletto non e' un backup: si verifica subito, finche' c'e'
# ancora qualcuno che legge l'errore.
esito=$(sqlite3 "$snapshot" 'PRAGMA integrity_check;')
if [[ "$esito" != "ok" ]]; then
	echo "integrity_check fallito su $snapshot: $esito" >&2
	rm -f "$snapshot"
	exit 1
fi

gzip -f "$snapshot"

# Gli snapshot piu' vecchi di GIORNI se ne vanno. Il filtro sul nome evita di
# cancellare qualunque altra cosa si trovi nella cartella.
find "$DEST" -maxdepth 1 -name 'famiglia-*.db.gz' -mtime "+$GIORNI" -delete

echo "snapshot creato: ${snapshot}.gz"
