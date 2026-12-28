# 08 — Architectuur: CTFx — eigen CTF-platform (vervanging van CTFd)

> **Status:** ontwerp — F0-beslissingen zijn vastgelegd (§8). Nog geen ontwikkeling
> gestart. Dit document is de blauwdruk waarop de beslissingen genomen worden.
> Geen commits, geen pushes.
>
> **Doel:** één op maat gebouwd platform dat CTFd + alle bijbehorende rommel (sidecars,
> nginx-upstreams, installer-scripts, sync-scripts) vervangt door één applicatie, één
> deploy, één keer te onderhouden.

---

## 1. Waarom vervangen?

### 1.1 Wat CTFd ons concreet kost

| # | Observatie op de VM | Gevolg |
|---|---------------------|--------|
| 1 | ~1.5 GB aan CTFd-images + MariaDB-container op een schijf die op 90% zit | Disk-druk |
| 2 | Twee systemen met overlappende verantwoordelijkheden: CTFd (accounts/flags/score) + FastAPI-controller (launches/containers) | Twee deployments, twee DB-schema's, twee logboeken |
| 3 | Challenges niet klikbaar voor spelers (#6): plugin-architectuur van CTFd (challenge-types) bleek te fragiel | Spelers kunnen niet bij challenges |
| 4 | Webshell vereist een nginx-sidecar per team + een installer-script met sudoers-recht + sandbox-fixes | 4+ mechanismen die stuk kunnen gaan (we hebben ze net gerepareerd, maar ze blijven onderhoudbelastend) |
| 5 | Gebruikers niet automatisch in containers (#6): launch.py-regressie (hardcoded `"passwd"`) — gefixt 27 dec, maar het mechanisme blijft handmatig | Breekbaar |
| 6 | Password-sync op de host liep eerder uit de hand (`/etc/shadow`-corruptie-emergency) | Script schreef host-auth-bestanden; hoog risico, geen meerwaarde |
| 7 | CTFd-bloat: we gebruiken < 10% (wave-structure, unlocks, hints-market, awards...) | Ongebruikelijke aanvalsoppervlakken + upgradesdruk |

### 1.2 Wat een eigen platform ons geeft

- **Één platform**: registratie, login, challenges, flags, score, webshell, admin-panel,
  meldingen — alles in één app, één deploy, één systemd-unit.
- **Geen sidecars meer**: de webterminal is een WebSocket-route ín de app zelf
  (docker exec → PTY). Geen nginx-upstreams, geen installer, geen poortjes per team.
- **Users should have it easy**: registreren met vives-mail → wachtwoord kiezen →
  instant access. Challenges zijn gewone klikbare pagina's, geen plugin-types.
- **Onderhoudbaar door studenten**: Python met weinig dependencies, geen build-chain
  (geen webpack/vite), server-side gerenderde UI.
- **Beveiliging per design**: nooit host-auth-bestanden raken; wachtwoorden binnen
  containers alleen via `docker exec`; alle sudo-paden kunnen verdwijnen.

---

## 2. Hoog architectuuroverzicht

```mermaid
flowchart TB
    subgraph VM["VM 10.20.238.211 (Debian, rootless docker als docker-runner)"]
        subgraph APP["CTFx (1 FastAPI-proces, systemd: ctfx.service)"]
            WEB["Weblaag<br/>Jinja2 + HTMX + xterm.js"]
            API["REST/JSON API"]
            WS["WebSocket-bridge<br/>(docker exec → PTY)"]
            ORCH["Orchestrator<br/>(docker CLI via rootless socket)"]
            NOTIFY["Meldingen-bus<br/>(SSE)"]
            AUTH["Auth & sessies<br/>(cookies, argon2id)"]
        end
        DB[("MariaDB<br/>(bestaand, hergebruikt)")]
        subgraph DOCKER["Rootless docker (docker-runner)"]
            C1["challenge-container team01"]
            C2["challenge-container team02"]
            CN["..."]
        end
    end

    U["Spelers (~12, browser)"] -->|"https://cyberrange.ctf"| NGINX
    NGINX["nginx (host, TLS + reverse proxy)"] --> APP
    WEB --- API
    WEB --- WS
    API --> DB
    ORCH --> DOCKER
    WS -->|"docker exec -it"| DOCKER
    NOTIFY -.->|"Server-Sent Events"| WEB
```

Eén proces, één poort (9001), nginx als TLS-eindpunt. De docker-socket van
docker-runner wordt benaderd via diens rootless socket; de app draait zelf als
`docker-runner` en heeft dan **geen sudo nodig** — het grootste beveiligingsprobleem
van het huidige ontwerp verdwijnt vanzelf.

---

## 3. Componenten

### 3.1 Weblaag

- **Jinja2 templates + HTMX 2.x** voor interactie (knoppen, tabellen, live updates) —
  geen SPA-build-chain, één taal (Python), makkelijk te onderhouden door studenten.
- **xterm.js** (client-side library, via CDN of lokaal meegeleverd) uitsluitend voor de
  webterminal.
- Pagina's:

| Route | Doel |
|-------|------|
| `/` | Dashboard: challenges, status, live-meldingen |
| `/register`, `/login` | Registratie (vives-mail-domeinvereiste), login |
| `/challenge/<code>` | Beschrijving, status (live/niet live), "Verbind" → terminal |
| `/challenge/<code>/terminal` | Webterminal (xterm.js ↔ WebSocket) |
| `/scoreboard` | Team/rangschikking |
| `/admin` | Admin: challenges starten/stoppen/checken, users, teams (zie 3.7) |

### 3.2 Auth & rollen

- Roles: `player`, `operator` (admin). Teams: **invite-codes** (speler deelt een code,
  teamlid joinst zelf) **plus drag & drop toewijzing** in de admin-UI voor snelle
  handmatige correcties.
- Wachtwoorden: **argon2id** hashes in de DB.
- Sessies: signed cookies (eigen session-middleware), geen JWT-rotzooi.
- Vives-domeinvereiste bij registratie (regex op e-maildomein, whitelist in config).

### 3.3 Datamodel (MariaDB, SQLAlchemy 2)

```
users       (id, email, username, password_hash, role, created_at)
teams       (id, name, invite_code, created_at)
memberships (user_id, team_id, role)          -- n:m, scaffold voor schaalbaarheid
challenges  (id, code, title, description, category, team_scope, docker_image,
             enabled)
instances   (id, challenge_id, team_id, container_name, status,          -- running/stopped
             started_at, stopped_at, terminal_available)
flags       (id, challenge_id, flag_value, case_sensitive)
submissions (id, user_id, flag_id, submitted_at, correct)
audit_log   (id, user_id, action, target, detail, created_at)
notifications (id, message, level, created_at, active)                   -- SSE-feed
```

Notes: `team_scope` = `global` of `per_team`. Er draait maximaal één challenge per team
tegelijk: bij het starten van een challenge wordt het andere instant van dat team eerst gestopt.

### 3.4 Orchestrator (launch & stop)

- Vervangt de huidige controller-logica (`controller/`, `launch.py`) maar zonder het
  nginx-sidecar-mechanisme:
  - Per team: container aanmaken (`docker run -d --name cyberrange-<challenge>-<team>`),
    teamleden aanmaken in de container (`useradd`), instantie als "ready" melden.
  - Stoppen: `docker stop` + optioneel `docker rm`.
- **Gebruikers aanmaken in containers** (vervangt host-password-sync):
  - Bij launch krijgt elk teamlid een account in de teamcontainer (`useradd`).
    Het CTFx-wachtwoord van de speler wordt in het image omgezet naar een
    sha512-crypt hash (`$6$…`) en met `docker exec -i <container> chpasswd -e`
    weggeschreven — host-auth-bestanden worden nooit geraakt.
  - Zo is het wachtwoord binnen de container identiek aan het CTFx-wachtwoord
    en kan de speler met dezelfde credentials inloggen op CTFx en in de
    webterminal.
  - **NOOIT** host-auth-bestanden worden geraakt — de shadow-corruptie-bug-klasse
    bestaat niet meer in dit ontwerp.
- **Gezonde defaults**: geen `privileged`, geen `host-network`, geen docker-socket-mount
  in challenge-containers; het bestaande geharde `launch-challenge.sh`-script is het
  referentie-voorbeeld.
- Status-polling: asyncio achtergrondtaak (geen Celery nodig) die `docker inspect`
  per actieve instantie periodiek checkt en status-updates wegschrijft.

### 3.5 Webterminal (de grootste vereenvoudiging)

Huidige situatie: per team een webshell-sidecar + nginx-upstream + installer + sudoers.
Nieuwe situatie: **geen sidecars**.

```
Browser (xterm.js) ⇄ WebSocket /ws/terminal/<instance_id>
        ⇄ FastAPI-bridge (in het platform-proces)
        ⇄ docker exec -it -u <gebruiker> <container> /bin/bash   (via PTY)
```

- De bridge valideert: sessie → gebruiker is lid van het team van deze instantie →
  instantie draait. Dan `docker exec -it -u <lid> <container>` via asyncio-subproces
  met een pseudo-terminal.
- Resize-propagatie (window-size), idle-timeout (bijv. 30 min), en een maximum
  aantal simultane terminals per team (resource-limiet).
- Alles binnen het bestaande systemd-proces: **geen** extra nginx-config, **geen**
  installer, **geen** sudoers-entry, **geen** sandbox-problemen (die we onlangs moesten
  repareren, maar ze verdwijnen als concept).

### 3.6 Meldingen (notificaties)

- `notifications`-table + SSE-route `/events`: wanneer een operator een challenge
  start/stopt, verschijnt er een banner "WEB-01 is nu live" bij alle teamleden.
  - SSE gekozen omdat dit eenrichtingsverkeer is — eenvoud gaat hier boven WebSocket's;
  (de terminal zelf blijft uiteraard WebSocket).

### 3.7 Admin panel (doel: zeer gebruiksvriendelijk)

- Challenge-lijst met status per team (running/stopped/feilend), met knoppen:
  **Start** / **Stop** / **Herstart** / **Check** (health = `docker inspect` +
  optioneel een health-commando in de container).
- **Drag & drop team-samenstelling** (SortableJS via CDN — geen build-chain):
  spelers slepen van "vrij" naar een team, omgekeerd kan ook.
- **Ad-hoc challenges**: operator maakt/bewerkt challenges via de UI (code, titel,
  beschrijving, category, docker-image, vlag) — geen herdeploy nodig.
- Users & teams beheren (toewijzen, deactiveren); invite-codes tonen/regenereren.
- Audit-log browserbaar.
- De huidige ops-UI (`/ops/login`, `/ops/launch`, `/ops/stop`, `/ops/emergency`)
  wordt hierbij opgenomen; de Emergency-knoop blijft (nu als "alles stoppen").

---

## 4. Security-ontwerp

| Aspect | Beslissing |
|--------|------------|
| Draaien als | `docker-runner` (bestaande rootless docker-groep) — **geen sudo meer nodig**, want `docker exec` kan als docker-runner |
| Sandbox | systemd-unit met `ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=true`; **geen** sudoers-entry meer → de hele Drop-in/override-class van problemen verdwijnt |
| Wachtwoorden | argon2id in platform-DB; in containers krijgt elk account een sha512-crypt hash van het CTFx-wachtwoord (`chpasswd -e`), zodat dezelfde credentials gelden op CTFx en in de terminal |
| Host-auth-bestanden | **NOOIT** schrijven (shadow-corruptie kan niet meer) |
| Challenge-isolatie | ongewijzigd: geen privileged, geen host-mounts, geen socket-mount; custom images bouwen als docker-runner |
| Secrets | wachtwoorden/hashes alleen in de DB; geen secrets in command-arguments of logs |
| Vives-domein | whitelist in config (`vives.be`, evt. andere school-domeinen) |

> **Opmerking over de schijf**: het platform zelf is licht (~150 MB image + bestaande
> MariaDB). CTFd + zijn sidecars + redis + extras verdwijnen bij de migratie →
> enorme disk-winst op een VM die nu op 90% zit.

---

## 5. Wat verdwijnt bij de migratie (decommission-list)

| Huidig | Verdwijnt omdat |
|--------|-----------------|
| CTFd (docker + sidecar webshell-container) | opgegaan in het platform |
| `webshell-install` / `webshell-upstream`-sidecar-scripts | terminal-bridge zit in de app |
| `/etc/nginx/conf.d/webshell-upstreams.inc` + dynamic-upstream-logica | nginx wordt een statische TLS-proxy naar poort 9001 |
| sudoers-entry voor de controller + `.d/override.conf` drop-ins | app draait als docker-runner, geen sudo |
| `/usr/local/sbin/cyberrangectf-sync-password.sh` | geen host-password-sync meer |
| redis/ctfd-cache | signed cookies |
| `/ops`-UI (aparte) | opgegaan in `/admin` |
| `cyberrange-controller.service` | opgegaan in `ctfx.service` |

---

## 6. Migratieplan (fasen — nog geen ontwikkeling voor approval)

| Fase | Inhoud | Raakt productie? |
|------|--------|------------------|
| **F0** | Approval van deze architectuur + open questions (§8) | ✅ afgerond — beslissingen vastgelegd in §8 |
| **F1** | Scaffolding: FastAPI-app, Jinja2/HTMX, auth (argon2id + cookies), datamodel + migrations (alembic) | nee |
| **F2** | Registratie/login + team-flow + vives-domein | nee |
| **F3** | Challenge-catalogus (eigen implementations van WEB-01/02, FOR-01/02, CRY-01/02) + flag-submissie + score | nee |
| **F4** | Orchestrator: launch/stop/check + gebruikers aanmaken in containers | nee (test op dummy) |
| **F5** | Webterminal (WebSocket-bridge) + meldingen (SSE) + admin panel | nee |
| **F6** | Data-export uit CTFd → import; nginx-upstream switch; **decommission** (§5); rollback venster | nee, cutover |

- **Geen tijdsschatten** — fasen op volgorde, elk met eigen verificatiestappen.
- **Rollback-strategie:** CTFd blijft onaangetast tot F6-expliciete sign-off;
  rollback = nginx-upstream terugzetten.

---

## 7. Schaalbaarheid

- **Huidig:** ~12 spelers, 4 teams van 3 — prima op één VM (nu 90% disk, maar na
  decommission ~1.5GB+ winst).
- **Ontwerpregels voor opschaling**:
  - `memberships` n:m scaffold (uitnodigingscodes) → geen hardcoded teamindeling.
  - Challenges `per_team` of `global` → meerdimensionale scope zonder herontwerp.
  - Stateless app (state in MariaDB + docker) → kan achter een load balancer of
    over meerdere VM's (n.v.t. met docker-socket-localiteit, tenzij per-VM-deployment).
  - MariaDB bestaat al + backups → geen data-migratie nodig bij scaling.
  - Connection pooling (SQLAlchemy) standaard.

---

## 8. Vastgelegde beslissingen (F0 — afgerond)

| # | Onderwerp | Beslissing |
|---|-----------|------------|
| 1 | Platformnaam | **CTFx** |
| 2 | Database | **MariaDB** (hergebruik bestaande deploy + backups) |
| 3 | UI-front-end | **Jinja2 + HTMX**, geen build-chain; drag & drop via SortableJS (CDN) |
| 4 | Teams | **Invite-codes + drag & drop** in admin-UI; doel: zeer gebruiksvriendelijk voor admins |
| 5 | Flags | **Gedeeld** over alle teams (huidig gedrag) |
| 6 | Ad-hoc challenges | **Ja** — operator toevoegen/bewerken via admin-UI, geen herdeploy |
| 7 | Terminal default-shell | **`/bin/bash`** |
| 8 | CTFd-accounts bij cutover | **Opnieuw registreren** (scores zijn test-data; hashes niet over te zetten) |

---

## 9. Mapping: huidige critical issues → oplossing in nieuw platform

| Issue | Oplossing in nieuw platform |
|-------|-----------------------------|
| #5 nginx start niet op boot | nginx wordt een statische TLS-proxy; geen dynamische config meer; systemd-enable blijft vanilla |
| #6 challenges niet klikbaar | Native catalogus met click-through; geen plugin-types |
| #6 geen webshell-knop | Terminal-knop op challenge-pagina; bridge altijd beschikbaar |
| #6 users niet automatisch in containers | Orchestrator provisioneert bij launch (geen wachtwoord nodig) |
| #6 geen connectie-test | Admin "Check"-knop per instantie + health-status |
| #6 geen notificaties bij start | SSE-banners + notification-backlog |
| Shadow-corruptie-emergency | Host-auth-bestanden zijn verboden terrein by design |
| Webshell-sandbox-bugs (dec) | Geen sidecars/installer/sudoers meer; verdwijnen als concept |
| Disk 90% | ~1.5GB+ obsolete images/services verdwijnen in F6 |