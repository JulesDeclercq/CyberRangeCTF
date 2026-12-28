# Runbook: installatie

Korte installatie- en herinstallatieprocedure. De volledige negen-fase uitwerking met configuratie staat in [../deployment/deploy.md](../deployment/deploy.md).

## Wat je nodig hebt

Een verse Debian 13 VM met minimaal 2 vCPU, 8 GB RAM en 16 GB opslag. Toegang tot de VM via SSH. Een TLS-certificaat en DNS-record voor `cyberrange.ctf`.

## Volgorde

1. **Voorbereiding** — IP instellen, DNS, TLS-cert, beheernetwerk, back-uplocatie.
2. **Debian 13 basis** — updates, `docker-runner`-gebruiker aanmaken (met shell, want rootless Docker draait onder deze gebruiker; geen sudo).
3. **Firewall** — nftables default-deny; alleen :443 (HTTPS) en :22 (beheer) open.
4. **Rootless Docker** — subuid/subgid instellen, user-service starten, cgroup-limieten testen.
5. **Platform** — CTFx (FastAPI) op :9001, MariaDB op :3306, Nginx op :443. Alles op `127.0.0.1`.
6. **Webshell** — de ingebouwde WebSocket-terminal (xterm.js) zit al in CTFx; geen aparte ttyd-sidecars meer nodig.
7. **Challenges** — zes images bouwen en per image de controlepunten afvinken.
8. **Monitoring + noodstop** — configureren en testen.

## Na-installatie checks

- `nft list ruleset` toont default-deny met alleen :443 en :22 open.
- CTFx bereikbaar op `127.0.0.1:9001` via Nginx op :443.
- Webshell via CTFx geeft alleen de eigen teamterminal.
- CTFx-API alleen op localhost (niet bereikbaar van buiten).
- Testcontainer respecteert RAM/CPU/PID-limieten.
- Noodstop werkt (zie [noodstop.md](./noodstop.md)).

## Veelgemaakte fouten

- Docker-socket of hostmount per ongeluk in een challengeimage → direct weghalen.
- Secrets in Git gecommit of in container-labels gezet → verplaatsen naar `.env` of secretopslag.
- Poort per ongeluk extern gebonden → terugzetten op `127.0.0.1`.
