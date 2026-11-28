# Deploy sul VPS — Fase 5

Come la Dashboard Famiglia passa dal portatile a una macchina raggiungibile da
fuori casa, su HTTPS. Le decisioni sono spiegate nel piano della Fase 5; qui ci
sono solo i comandi, in ordine, con quello che devono rispondere.

I file di configurazione citati stanno tutti in `deploy/`, versionati insieme al
codice: `Caddyfile`, `famiglia.service`, `famiglia-backup.{sh,service,timer}`,
`duckdns-refresh.{sh,service,timer}`, `deploy.sh`.

## In breve

- Un **piccolo VPS europeo** (1 vCPU, 1 GB RAM, 20 GB di disco, pochi euro al
  mese) con **Debian**.
- Il nome e' un sottodominio **DuckDNS** gratuito:
  `tuo-sottodominio.duckdns.org`.
- **Caddy** sta davanti e prende da solo il certificato Let's Encrypt;
  l'applicazione ascolta solo su `127.0.0.1:8000` e non e' raggiungibile
  altrimenti.
- **systemd** tiene su il processo e lo rifa' partire dopo un riavvio.
- Il codice arriva con `git pull` da un **repository privato su GitHub**; il
  database sta **fuori** dal repository, in `/var/lib/famiglia/`.
- `APP_ENV=production` spegne l'header `X-Person-Id` e nasconde `/docs`.

## Convenzioni

Due macchine, due terminali diversi. Ogni blocco e' etichettato:

- **[portatile]** — PowerShell su Windows. Attenzione: `curl` in PowerShell e'
  un alias di `Invoke-WebRequest` e non capisce `-I`. Dove serve curl vero si
  scrive **`curl.exe`**.
- **[VPS]** — bash su Debian, dentro una sessione SSH.

Dove compare `<ip>` va l'indirizzo IPv4 del VPS, dove compare `<utente-github>`
il tuo nome utente GitHub.

## Cosa serve avere sottomano

- Un account presso il provider del VPS, con un metodo di pagamento.
- Un account GitHub.
- Il token di DuckDNS (si legge sulla pagina di duckdns.org dopo il login).
- Un'ora abbondante la prima volta. Dal passaggio 10 in poi l'app e' su.

---

## 1. [portatile] La chiave SSH

Windows 10 ha OpenSSH incluso: niente PuTTY, niente WSL.

```powershell
ssh-keygen -t ed25519 -C "admin-portatile"
```

Invio su tutte le domande: il percorso predefinito
`C:\Users\<utente>\.ssh\id_ed25519` va bene. Una passphrase e' consigliata.

Se piu' avanti SSH rifiutasse la chiave con `UNPROTECTED PRIVATE KEY FILE`, il
file ha permessi troppo larghi. Si stringono cosi':

```powershell
icacls "$env:USERPROFILE\.ssh\id_ed25519" /inheritance:r /grant:r "$($env:USERNAME):(R)"
```

La chiave **pubblica** — quella che si copia in giro — si legge con:

```powershell
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub"
```

> La chiave privata esiste **solo** sul portatile. Se la perdi, perdi l'accesso
> al VPS. Tienine una copia nel gestore di password o su una chiavetta.

## 2. [portatile] Il repository privato su GitHub

Oggi il progetto esiste solo sul portatile: `git remote -v` non risponde
niente. Questo passaggio e' anche la prima copia del codice da un'altra parte.

1. Su github.com: **New repository** → nome `famiglia-dashboard` → **Private** →
   nessun README e nessun `.gitignore` (ci sono gia').
2. Poi:

```powershell
cd .\dashboard-famiglia
git remote add origin git@github.com:<utente-github>/famiglia-dashboard.git
git push -u origin main
```

`.gitignore` esclude gia' `.env`, `*.db` e `backups/`: nessun segreto e nessun
dato di famiglia parte insieme al codice. Vale la pena controllarlo una volta —
non deve stampare niente:

```powershell
git ls-files | Select-String -Pattern "\.env$|\.db$"
```

## 3. [portatile] Il sottodominio DuckDNS

Su <https://www.duckdns.org>: login, poi crea il sottodominio
**`tuo-sottodominio`**. L'IP si imposta al passaggio 5, quando il VPS
esiste. Copia il **token** dalla stessa pagina: serve al passaggio 12.

> Questo nome e' l'identita' della PWA. Cambiarlo dopo significa che ogni
> iPhone riparte da zero: token del dispositivo perso, notifiche da riattivare.
> Si sceglie una volta sola.

## 4. [pannello del provider] Il VPS

Nel pannello del provider: crea un VPS Linux (1 vCPU, 1 GB RAM,
20 GB SSD), immagine **Debian**, la versione piu' recente disponibile.

Se il pannello permette di associare una **chiave SSH** alla creazione, incolla
la pubblica del passaggio 1. Se non lo permette, userai la password iniziale
fornita dal provider: il passaggio 6 la rende irrilevante.

Guarda anche se esistono i **security group** (un filtro a monte della
macchina). Se ci sono, apri solo 22, 80 e 443. Se non ci sono non e' un
problema: il passaggio 13 fa lo stesso lavoro sulla macchina.

Annota l'**IPv4** assegnato.

## 5. [portatile] Puntare il nome al VPS

```powershell
curl.exe "https://www.duckdns.org/update?domains=tuo-sottodominio&token=<token>&ip=<ip>"
```

Risposta attesa: `OK`.

Verifica che sia propagato (di solito e' immediato):

```powershell
Resolve-DnsName famiglia.example.org
```

Deve mostrare **`<ip>`**. Non andare avanti fino a Caddy (passaggio 11) finche'
questo non e' vero: il certificato si ottiene con una challenge sulla porta 80,
e ritentare a vuoto consuma i limiti di emissione di Let's Encrypt.

## 6. [VPS] Primo accesso e messa in sicurezza

```powershell
ssh root@<ip>
```

Da qui in avanti si e' sul VPS.

**Utente umano**, con `sudo` e la stessa chiave:

```bash
adduser --disabled-password --gecos "" admin
usermod -aG sudo admin
mkdir -p /home/admin/.ssh
cp /root/.ssh/authorized_keys /home/admin/.ssh/authorized_keys
chown -R admin:admin /home/admin/.ssh
chmod 700 /home/admin/.ssh
chmod 600 /home/admin/.ssh/authorized_keys
```

Se il pannello non aveva accettato la chiave, incollala a mano in
`/home/admin/.ssh/authorized_keys` invece di copiarla da quella di root.

**Utente di servizio**, quello che eseguira' l'applicazione. Non ha shell di
login e non deve poter entrare nella macchina:

```bash
useradd --system --create-home --home-dir /home/famiglia --shell /usr/sbin/nologin famiglia
```

**Aggiornamenti automatici e fuso orario:**

```bash
apt update && apt full-upgrade -y
apt install -y unattended-upgrades
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
timedatectl set-timezone UTC
```

Il server resta a **UTC**: il backend ragiona in UTC e converte solo nel testo
delle notifiche (`docs/notifiche.md` §3).

**Chiudere la porta alla password.** Prima apri **un secondo terminale** e
verifica che `ssh admin@<ip>` funzioni con la chiave. Solo dopo:

```bash
printf 'PasswordAuthentication no\nPermitRootLogin no\nPubkeyAuthentication yes\n' > /etc/ssh/sshd_config.d/99-famiglia.conf
systemctl restart ssh
```

Da adesso si entra come `admin` e si usa `sudo`.

**Lo swap.** Con 1 GB di RAM l'unico momento a rischio e' `pip install`, che
senza swap puo' farsi uccidere dall'OOM killer a meta' installazione:

```bash
fallocate -l 1G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf
free -h
```

`free -h` deve mostrare `1,0Gi` di Swap.

## 7. [VPS] I pacchetti che servono

```bash
sudo apt install -y git curl sqlite3 python3-venv python3-pip dnsutils ufw
```

`sqlite3` serve agli snapshot (`.backup`), `dnsutils` porta `dig`.

## 8. [VPS] Il codice

Una chiave dedicata per l'utente di servizio, da mettere fra le **Deploy keys**
del repository **senza** permesso di scrittura: il VPS deve poter leggere il
codice, non modificarlo.

```bash
sudo -u famiglia ssh-keygen -t ed25519 -f /home/famiglia/.ssh/id_ed25519 -N ""
sudo cat /home/famiglia/.ssh/id_ed25519.pub
```

Copia quella riga in GitHub: repository → **Settings** → **Deploy keys** →
**Add deploy key** → incolla → **non** spuntare "Allow write access".

Poi il clone e l'ambiente virtuale:

```bash
sudo mkdir -p /opt/famiglia
sudo chown famiglia:famiglia /opt/famiglia
sudo -u famiglia git clone git@github.com:<utente-github>/famiglia-dashboard.git /opt/famiglia
sudo -u famiglia python3 -m venv /opt/famiglia/backend/.venv
sudo -u famiglia /opt/famiglia/backend/.venv/bin/pip install -r /opt/famiglia/backend/requirements.txt
```

Controlla che gli script siano arrivati **eseguibili** — il bit viene dal
repository, perche' Git su Windows non lo mette da solo:

```bash
ls -l /opt/famiglia/deploy/*.sh
```

Devono essere `-rwxr-xr-x`. Se fossero `-rw-r--r--`:
`sudo -u famiglia chmod +x /opt/famiglia/deploy/*.sh`.

## 9. [VPS] Configurazione, database, chiavi

Le cartelle dei dati, fuori dal repository:

```bash
sudo mkdir -p /var/lib/famiglia /var/backups/famiglia
sudo chown famiglia:famiglia /var/lib/famiglia /var/backups/famiglia
sudo chmod 750 /var/lib/famiglia
```

Le **chiavi VAPID di produzione** si generano qui e non escono mai da qui:

```bash
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/python -m app.push keys --subject mailto:admin@example.org'
```

Stampa tre righe gia' pronte da incollare nel `.env`, insieme alle altre due.
Crea il file con `sudo -u famiglia nano /opt/famiglia/.env` e mettici:

```
APP_ENV=production
DATABASE_URL=sqlite:////var/lib/famiglia/famiglia.db
VAPID_PUBLIC_KEY=...incolla...
VAPID_PRIVATE_KEY=...incolla...
VAPID_SUBJECT=mailto:admin@example.org
```

Poi stringi i permessi:

```bash
sudo chmod 600 /opt/famiglia/.env
sudo chown famiglia:famiglia /opt/famiglia/.env
```

Quattro barre in `DATABASE_URL`: `sqlite:///` piu' il percorso assoluto.

> Le chiavi VAPID **non vanno rigenerate a cuor leggero**: cambiarle invalida
> tutte le sottoscrizioni, e ogni telefono deve riattivare le notifiche.

Schema e dati iniziali:

```bash
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/alembic upgrade head'
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/python -m app.seed'
```

E gia' che il Python del server e' pronto, la verifica che vale piu' di tutte:

```bash
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/python -m pytest -q'
```

94 test verdi. Se qualcosa fallisce qui e passa sul portatile, e' una
differenza fra le due versioni di Python: meglio scoprirlo adesso che in
produzione.

## 10. [VPS] Il servizio

```bash
sudo cp /opt/famiglia/deploy/famiglia.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now famiglia
sudo systemctl status famiglia --no-pager
curl -fsS http://127.0.0.1:8000/health
```

Attesi: `active (running)` e `{"status":"ok"}`.

Il permesso di riavviare il servizio, e nient'altro, all'utente `famiglia` —
serve a `deploy.sh`:

```bash
echo 'famiglia ALL=(root) NOPASSWD: /usr/bin/systemctl restart famiglia' | sudo tee /etc/sudoers.d/famiglia-restart
sudo chmod 440 /etc/sudoers.d/famiglia-restart
sudo visudo -c
```

## 11. [VPS] Caddy e HTTPS

Prima ricontrolla il DNS, **dal VPS**:

```bash
dig +short famiglia.example.org
```

Deve rispondere l'IP del VPS. Se no, torna al passaggio 5.

Installazione dal repository ufficiale:

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy
```

Poi la configurazione:

```bash
sudo cp /opt/famiglia/deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo journalctl -u caddy -n 30 --no-pager
```

Nel log deve comparire l'ottenimento del certificato. Il primo puo' richiedere
qualche decina di secondi.

## 12. [VPS] I due timer

**Snapshot notturno del database:**

```bash
sudo cp /opt/famiglia/deploy/famiglia-backup.service /etc/systemd/system/
sudo cp /opt/famiglia/deploy/famiglia-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now famiglia-backup.timer
sudo systemctl start famiglia-backup.service
ls -l /var/backups/famiglia/
```

**Rinfresco del sottodominio DuckDNS**, cosi' non scade per inattivita'. Crea
`/etc/famiglia/duckdns.env` con `sudo nano` e mettici due righe:

```
DUCKDNS_DOMAIN=tuo-sottodominio
DUCKDNS_TOKEN=...il tuo token...
```

Poi:

```bash
sudo chown famiglia:famiglia /etc/famiglia/duckdns.env
sudo chmod 600 /etc/famiglia/duckdns.env
sudo cp /opt/famiglia/deploy/duckdns-refresh.service /etc/systemd/system/
sudo cp /opt/famiglia/deploy/duckdns-refresh.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now duckdns-refresh.timer
sudo systemctl start duckdns-refresh.service
sudo journalctl -u duckdns-refresh -n 5 --no-pager
```

Atteso: `DuckDNS aggiornato: tuo-sottodominio.duckdns.org`.

```bash
systemctl list-timers --no-pager | grep -E 'famiglia|duckdns'
```

## 13. [VPS] Firewall

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

Tutto il resto chiuso in ingresso, compresa la 8000 — che comunque ascolta solo
su localhost.

---

## 14. Verifica end-to-end

In ordine. Ogni punto ha un esito osservabile.

**Infrastruttura.** I punti 1, 2, 3 e 5 si fanno **dal portatile**, perche'
devono dimostrare che la macchina risponde da internet.

| | comando | atteso |
|---|---|---|
| 1 | **[portatile]** `curl.exe -I http://famiglia.example.org/` | `308` verso `https://` |
| 2 | **[portatile]** `curl.exe -I https://famiglia.example.org/` | `200`, certificato valido |
| 3 | **[portatile]** `curl.exe https://famiglia.example.org/health` | `{"status":"ok"}` |
| 4 | **[VPS]** `sudo ss -tlnp` | la 8000 ascolta solo su `127.0.0.1` |
| 5 | **[portatile]** `Test-NetConnection famiglia.example.org -Port 8000` | `TcpTestSucceeded : False` |
| 6 | **[VPS]** `free -h` e `sudo ufw status` | swap 1 GB attivo; aperte solo 22, 80, 443 |

**Applicazione**

| | comando | atteso |
|---|---|---|
| 7 | **[portatile]** `curl.exe -H "X-Person-Id: 1" https://famiglia.example.org/api/board` | **401** — l'header di sviluppo e' morto in produzione |
| 8 | **[portatile]** `curl.exe -I https://famiglia.example.org/openapi.json` | **404** — lo schema non e' pubblico |
| 9 | **[VPS]** il `pytest` del passaggio 9 | 94 test verdi |
| 10 | **[VPS]** `sudo systemctl restart famiglia` | torna su in pochi secondi |
| 11 | **[VPS]** `sudo reboot` | app e Caddy tornano da soli, senza toccare niente |

**Il giro vero, sull'iPhone.** Prima genera una chiave monouso:

```bash
sudo -u famiglia bash -c 'cd /opt/famiglia/backend && .venv/bin/python -m app.devices new --person Luca --label "iPhone di Luca"'
```

12. Safari sull'iPhone → `https://famiglia.example.org` →
    Condividi → **Aggiungi alla schermata Home**. Aprire l'app **dall'icona**,
    non dalla scheda di Safari: senza questo passaggio iOS non concede le
    notifiche.
13. Inserire la chiave monouso → compare la board.
14. "Attiva le notifiche" → iOS chiede il permesso → accettare.
15. Creare un compito con promemoria fra due minuti → alla scadenza la notifica
    arriva **a schermo bloccato**, su tutti i telefoni sottoscritti → toccarla →
    "Ci vado io" → la board mostra "preso da ...".
16. Ripetere con un compito gia' preso in carico: **nessuna notifica**, e
    `sudo journalctl -u famiglia | grep -i promemoria` mostra la riga che
    spiega perche'.

**Backup**

```bash
sudo systemctl start famiglia-backup.service
sudo ls -l /var/backups/famiglia/
sudo zcat /var/backups/famiglia/famiglia-*.db.gz > /tmp/prova.db
sqlite3 /tmp/prova.db "select count(*) from people"
rm /tmp/prova.db
```

E la copia fuori dal VPS, **[portatile]**:

```powershell
scp admin@<ip>:/var/backups/famiglia/famiglia-*.db.gz .\backup-famiglia\
```

> Gli snapshot sul VPS proteggono da "ho cancellato la cosa sbagliata". **Non**
> proteggono dal VPS che sparisce: solo la copia sul portatile copre quel caso.
> Vale la pena metterla in Utilita' di pianificazione, una volta a settimana.

---

## 15. Operazioni di tutti i giorni

**Pubblicare una modifica.** Dal portatile `git push`, poi sul VPS:

```bash
/opt/famiglia/deploy/deploy.sh
```

Fa tutto in ordine: `git pull`, dipendenze, **copia di sicurezza del
database**, migrazioni, riavvio, e due verifiche — prima l'app in locale, poi
tutta la catena da fuori. Se un passaggio fallisce si ferma li'.

**Guardare cosa succede:**

```bash
sudo journalctl -u famiglia -f          # applicazione
sudo journalctl -u caddy -n 50          # certificato, proxy
sudo systemctl status famiglia
```

**Nuova chiave per un familiare, elenco dei dispositivi, revoca:**

```bash
cd /opt/famiglia/backend
sudo -u famiglia .venv/bin/python -m app.devices new --person Nonna --label "iPhone di Nonna"
sudo -u famiglia .venv/bin/python -m app.devices list
sudo -u famiglia .venv/bin/python -m app.devices revoke <id>
```

**Rimettere il database da uno snapshot:**

```bash
sudo systemctl stop famiglia
sudo -u famiglia bash -c 'zcat /var/backups/famiglia/famiglia-AAAAMMGG-HHMMSS.db.gz > /var/lib/famiglia/famiglia.db'
sudo systemctl start famiglia
curl -fsS http://127.0.0.1:8000/health
```

## 16. Se qualcosa non torna

| sintomo | dove guardare |
|---|---|
| il certificato non arriva | `dig +short famiglia.example.org` punta al VPS? la 80 e' aperta? poi `journalctl -u caddy -n 50` |
| 502 da Caddy | l'applicazione e' giu': `systemctl status famiglia`, `journalctl -u famiglia -n 50` |
| `bad interpreter: /bin/bash^M` | uno script e' arrivato con fine-riga Windows: controlla `.gitattributes` e rifa' il clone |
| `Permission denied` su `deploy.sh` | manca il bit di esecuzione: `chmod +x /opt/famiglia/deploy/*.sh` |
| le notifiche non partono | `journalctl -u famiglia` e cerca `promemoria` o `vapid`: quasi sempre e' il `.env` senza le tre chiavi |
| `database is locked` nei log | non dovrebbe succedere a questo carico; se succede, e' il momento di valutare il journal in modalita' WAL |
| l'app non riparte dopo un reboot | `systemctl is-enabled famiglia` deve dire `enabled` |

## Cosa resta fuori, di proposito

- **Niente CI/CD e niente Docker**: un solo sviluppatore, una sola macchina.
  `git pull` piu' `systemctl restart` e' meno roba da mantenere.
- **Niente monitoraggio esterno** oltre ai log: se servira', un ping gratuito
  su `/health` si aggiunge in cinque minuti.
- **La consegna delle chiavi ai familiari e la prova sul campo sono la Fase 6.**
  Qui si arriva fino a "funziona sul mio iPhone".
