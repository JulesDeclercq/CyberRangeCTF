# Deployment

De deploymentcode is de reproduceerbare installatie van de CyberRange op VM 650 in Smith-box (Debian 13, 2 vCPU / 8 GB / 16 GB). Hieronder de negen installatiefasen, de kernconfiguratie en de aansluiting op de acceptatiecriteria. Het draaiboek voor een run is [draaiboek.md](../deliverables/draaiboek.md); de installatietips voor de dagelijkse omgeving staan in [installatie.md](../runbooks/installatie.md).

## Fase 1 — Voorbereiding

Voor we ook maar één packet sturen: IP `10.20.238.211` in het devbit-subnet, DNS-record en TLS-certificaat voor `:443`, firewallregels op de hypervisor voor het beheernetwerk, en een back-uplocatie buiten de VM. Niets hiervan is optioneel — zonder DNS en cert werkt `https://cyberrange.ctf` simpelweg niet.

## Fase 2 — Debian 13-basis

1. Proxmox-snapshot nemen vóór elke wijziging.
2. `apt` updaten en upgraden; `docker-runner`-gebruiker aanmaken (met shell, want rootless Docker draait onder deze gebruiker; geen sudo).
3. Directories aanleggen: challenges, logs, back-ups, config.

## Fase 3 — nftables

Default-deny beleid. Alleen expliciet toegestaan:
- `:443` (Nginx/CTFx) vanuit campus/devbit.
- `:22` uitsluitend uit het beheernetwerk.
- `127.0.0.1`: `:9001` CTFx, `:3306` MariaDB.

```
# voorbeeld: default-deny, alleen expliciete poorten
table inet filter {
  chain input {
    iif "lo" accept
    ct state established,related accept
    tcp dport 443 accept
    tcp dport 22 ip saddr {<beheernetwerk>} accept
    ct state new drop
  }
}
```

## Fase 4 — Rootless Docker

Rootless Docker draait als de gebruiker `docker-runner`, niet als root. Daarmee is een container-escape niet automatisch een root-escape op de host.

- UID/GID-bereiken instellen in `/etc/subuid` en `/etc/subgid`.
- Docker als user service starten (geen daemonset).
- cgroup-limieten testen: een testcontainer met 512 MB / 0.35 vCPU / PID 128.

```
sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 docker-runner
sudo -u docker-runner dockerd-rootless.sh &
```

## Fase 5 — CTFx, MariaDB, Nginx

- CTFx (FastAPI) als systemd-service (`ctfx.service`), gebonden op `127.0.0.1:9001`.
- MariaDB draait als rootless-container op `:3306`.
- Nginx voor TLS op `:443` met reverse proxy naar CTFx.
- Secrets (database-wachtwoord, session-secret) in `.env`, nooit in Git.

## Fase 6 — Webshells (ingebouwd in CTFx)

Geen SSH-poort voor studenten — terminale toegang verloopt volledig via de browser. CTFx bevat een ingebouwde WebSocket-webshell-terminal (xterm.js). Elke challenge-pagina heeft een webshell-knop die een WebSocket-verbinding opent naar de teamcontainer. Geen shell-toegang tot de host, geen toegang tot andere teamcontainers.

## Fase 7 — Orchestrator (in CTFx)

De orchestrator is een module binnen CTFx (zelfde proces). Hij beheert de levenscyclus van challenge-instances via rootless Docker: `IDLE → LAUNCHING → RUNNING → STOPPING → STOPPED`. Bij een start gebeurt er team-detectie, container-launch, flag-generatie en user-aanmaak. Bij een stop wordt de container verwijderd.

## Fase 8 — Challengeimages

Zes images (zie [challengecatalogus](../deliverables/challengecatalogus.md)). Per image controlepunten:
1. `--network none`.
2. Geen privileged.
3. Minimale caps + `no-new-privileges`.
4. Read-only root FS.
5. RAM 512 MB, CPU 0.35, PID 128.
6. Geen Docker socket of hostmounts.
7. Geen plaintext flags in labels/args/logs.
8. Initialisatiescript leest flags via beveiligde overdracht (stdin).

## Fase 9 — Monitoring en noodstop

- Monitoring: CPU en RAM >85% alert, schijf <15% vrij alert.
- Noodstop: afzonderlijke bevestiging, toont nooit plaintext flags, werkt ook zonder CTFx-bereikbaarheid.
- Zie [noodstop.md](../runbooks/noodstop.md).

## Acceptatiecriteria

De definitieve lijst van 28 acceptatiecriteria (infra, resourcebudget, rootless, limieten, HTTPS, registratie, teams, accounts, terminals, isolatie, challenges, flags, scoring, lifecycle, cleanup, monitoring, dry-run, backup, Smith-isolatie) wordt doorlopen tijdens de dry-run. De uitkomst wordt vastgelegd in [escape-testbewijs.md](../deliverables/escape-testbewijs.md) en [07-evaluatie.md](../07-evaluatie.md).
