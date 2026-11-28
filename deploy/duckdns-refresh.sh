#!/usr/bin/env bash
# Rinfresca il sottodominio DuckDNS — Fase 5, vedi docs/deploy.md.
#
# L'IP del VPS e' statico, quindi non serve un aggiornatore dinamico: questa
# chiamata serve solo a dire a DuckDNS che il sottodominio e' ancora vivo.
# Perderlo significherebbe famiglia fuori dall'app e PWA da reinstallare.
#
# Le due variabili arrivano da /etc/famiglia/duckdns.env (permessi 0600) via
# EnvironmentFile: il token non compare mai in questo file ne' nei log.
set -euo pipefail

: "${DUCKDNS_DOMAIN:?manca DUCKDNS_DOMAIN (vedi /etc/famiglia/duckdns.env)}"
: "${DUCKDNS_TOKEN:?manca DUCKDNS_TOKEN (vedi /etc/famiglia/duckdns.env)}"

# ip= vuoto: DuckDNS usa l'indirizzo da cui arriva la richiesta, cosi' l'IP del
# VPS non va scritto da nessuna parte e un eventuale cambio si corregge da solo.
risposta=$(curl -fsS --max-time 30 \
	"https://www.duckdns.org/update?domains=${DUCKDNS_DOMAIN}&token=${DUCKDNS_TOKEN}&ip=")

if [[ "$risposta" != "OK" ]]; then
	echo "DuckDNS ha risposto '$risposta' per ${DUCKDNS_DOMAIN}" >&2
	exit 1
fi

echo "DuckDNS aggiornato: ${DUCKDNS_DOMAIN}.duckdns.org"
