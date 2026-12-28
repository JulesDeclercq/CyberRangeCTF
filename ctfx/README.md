# CTFx — eigen CTF-platform (F1–F6)

Dit is het eigen CTF-platform dat CTFd moet vervangen
(architectuurdokument: [`docs/08-architectuur-eigen-platform.md`](../docs/08-architectuur-eigen-platform.md)).
**Status: F1–F6 compleet — gedeployed op de VM (ctfx.service, poort 9001),
CTFd afgebroken (F6-runbook: [`docs/09-decommission-ctfd.md`](../docs/09-decommission-ctfd.md)).**

Stack: Python 3.11+ · FastAPI · Jinja2 + HTMX (geen build-chain) ·
SQLAlchemy 2 (async) · MariaDB · Alembic · argon2id + signed cookies.

## Structuur

```
.
├── alembic.ini              ← migratie-configuratie
├── requirements.txt         ← Python dependencies
├── .env.example             ← kopieer naar .env en vul in
├── ctfx/                    ← de app
│   ├── app.py               ← FastAPI entry point (routes + dashboard)
│   ├── admin.py             ← operator-paneel: users, teams, challenges, instances, emergency stop
│   ├── auth.py              ← argon2id, sessies, /register /login /logout
│   ├── teams.py             ← teammanagement, invite codes, drag & drop (F2)
│   ├── challenges.py        ← challenge-CRUD, catalogus, flag-submission,
│   │                          scoreboard (F3)
│   ├── orchestrator.py      ← Docker-lifecycle: launch/stop/check/poll (F4)
│   ├── terminal.py          ← webterminal WebSocket + SSE-notificaties (F5)
│   ├── flags.py             ← flag-generatie (CSPRNG, per-team ladders)
│   ├── notifications.py     ← SSE-stream (/events)
│   ├── audit.py             ← audit-log (audit_logs-tabel)
│   ├── seed.py              ← 6 voorbeeld-challenges + flags (F3)
│   ├── migrate_from_ctfd.py ← CTFd-daten → CTFx-migratie (F6)
│   ├── config.py            ← instellingen uit omgevingsvariabelen
│   ├── database.py          ← engine + sessies (SQLAlchemy async)
│   ├── models.py            ← 9 tabellen (users, teams, challenges, ...)
│   ├── templates/           ← Jinja2 HTML (base, login, register, teams,
│   │                          challenges, admin/challenge_*, ...)
│   ├── static/              ← htmx.min.js, custom.css, copy.js
│   └── tests/               ← pytest-suite (fake docker-CLI, ~92 tests)
└── migrations/              ← Alembic schema-migraties
    ├── versions/0001_initial_schema.py
    └── versions/0002_team_is_open.py
```

## Snelstart (lokaal)

Vereist: Python 3.11+ en een draaiende MariaDB.

```powershell
# 1. Virtual environment + dependencies
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configutie
Copy-Item .env.example .env
# Bewerk .env: DATABASE_URL en SECRET_KEY (zie hieronder)

# 3. Database opzetten
#    MariaDB: maak een database 'ctfx' en een gebruiker, vul ze in DATABASE_URL.
alembic upgrade head

# 4. Starten (vanuit de project-root!)
uvicorn ctfx.app:app --reload
# → http://127.0.0.1:9000
```

### SECRET_KEY genereren

```powershell
py -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Eerste operator-account

Registreer je via `/register` (e-mail moet op het whitelist-domein staan,
standaard `student.vives.be`), en promote daarna handmatig in MariaDB:

```sql
UPDATE users SET role = 'operator' WHERE email = 'jij@student.vives.be';
```

### Voorbeeld-challenges laden (F3)

Na het promoten tot operator kun je de catalogus vullen met zes voorbeeld-
challenges (WEB-01, WEB-02, FOR-01, FOR-02, CRY-01, CRY-02) inclusief één
flag per challenge:

```powershell
python -m ctfx.seed
```

Het script is idempotent: bestaande challenge-codes worden overgeslagen.
Challenges aanmaken/bewerken/flags toevoegen kan ook via `/admin/challenges`.

## Wat levert F3 op

| Route | Wie | Wat |
|---|---|---|
| `GET /admin/challenges` | operator | alle challenges (code, titel, categorie, scope, flags, instances, status) |
| `GET/POST /admin/challenges/create` | operator | challenge aanmaken (validatie: code uniek, geldige categorie/scope) |
| `GET/POST /admin/challenges/<id>/edit` | operator | challenge bijwerken |
| `POST /admin/challenges/<id>/toggle-enabled` | operator | aan/uit voor spelers |
| `POST /admin/challenges/<id>/add-flag` | operator | flag toevoegen (case-sensitive vinkje) |
| `GET /challenges` | ingelogd | catalogus per categorie, HTMX-categorie-filter, solve-status |
| `GET /challenges/fragment?category=` | ingelogd | filter-fragment voor de dropdown |
| `GET /challenge/<code>` | ingelogd | detail + submit-formulier + eigen geschiedenis |
| `POST /challenge/<code>/submit` | ingelogd | flag checken, inline HTMX-feedback, max 10/min per user |
| `GET /scoreboard` (+`/rows`) | ingelogd | team-rangschikking, ververst elke 30 s |

Scoring telt *opgeloste challenges* per team (de challenges-tabel heeft
geen points-kolom). Instance-status "running" toont de webterminal-knop —
de terminal zelf is F5 (`/challenge/<code>/instance` opent hem voor een
teamlid).

## Wat levert F4 op

De orchestrator (`ctfx/orchestrator.py`) beheert één Docker-container per
**challenge × team**. Er is bewust géén docker SDK gebruikt: alles loopt via
`asyncio.subprocess` naar de `docker`-CLI, één functie (`run_docker`) is de
enkelen plek waar de tests een fake instoppen.

| Route | Wie | Wat |
|---|---|---|
| `GET /admin/instances` | operator | alle instanties + startformulier (running bovenaan) |
| `POST /admin/instances/launch` | operator | één challenge starten: voor alle teams, of voor een aangeduide selectie |
| `POST /admin/instances/launch-all` | operator | alle enabled challenges voor alle teams |
| `POST /admin/instances/<id>/stop` | operator | container stoppen + verwijderen, status → `stopped` |
| `POST /admin/instances/<id>/check` | operator | `docker inspect` → JSON voor HTMX-verversing |
| `POST /challenge/<code>/instance` | ingelogd speler | eigen team starten/verversen (HTMX-fragment) |

Naast de routes:

- **Naamgeving** — container `cyberrange-<code-klein>-team<NN>`, waarbij
  `<NN>` het teamnummer uit de teamnaam volgt (team `team01` → `team01`,
  zodat de naam in de UI en het containernummer nooit uit de hand lopen).
  Het netwerk heet `crange-team<NN>` (één netwerk per team, wordt bij de
  eerste start aangemaakt).
- **Users provisionen** — bij het starten draait er voor elk teamslid
  `docker exec <container> useradd -m <username>`; het CTFx-wachtwoord wordt
  omgezet naar een sha512-crypt hash (`$6$…`) en met `chpasswd -e` weggeschreven
  via stdin — het wachtwoord verschijnt nooit in een proces-argv. In de
  container is het wachtwoord identiek aan het CTFx-wachtwoord. F5 voert de
  webterminal als die gebruiker uit.
- **Eén challenge per team** — bij het starten van een challenge wordt het
  eventueel andere instant dat dat team al draait eerst gestopt. Er draait
  dus maximaal één challenge per team tegelijk; een nieuwe start swapt per
  team van instant naar het gekozen één.
- **Achtergrond-poller** — `poll_instance_status()` draait als
  `asyncio.create_task` in de app-lifespan en vergelijkt elke 30 s de DB met
  docker, zodat een gemanueel gestopte of gecrashte container niet "running"
  blijft staan. Ook een container die outright verwijderd is ("no such object")
  wordt als gestopt gemarkeerd. Alle *andere* docker-fouten (daemon down,
  socket-permission, timeout) laten de rij onaangeroekt: die zeggen niets over
  de container.
- **Audit** — elke launch/stop schrijft een regel in `audit_logs` (user NULL =
  systeem).

### Testen zonder Docker

De suite draait met een in-memory fake van de docker-CLI, dus geen Docker
daemon en geen MariaDB nodig:

```powershell
pip install pytest pytest-asyncio httpx aiosqlite
python -m pytest ctfx\tests -q
```

`ctfx/tests/conftest.py` forcerert `DATABASE_URL` naar een weggooi-SQLite
bestand *vóór* `ctfx.database` wordt geïmporteerd; `ctfx/tests/fake_docker.py`
heeft een `fail_next`-haak om de foutafhandeling uit te testen.

### Deployen

Op de VM draait de app als de gebruiker `docker-runner` (rootless Docker, dus
geen sudo en geen sudoers-regels nodig). Voorbeeld `/etc/systemd/system/ctfx.service`:

```ini
[Unit]
Description=CTFx cyber range platform
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=exec
User=docker-runner
Group=docker-runner
WorkingDirectory=/home/docker-runner/ctfx
Environment=PATH=/home/docker-runner/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/home/docker-runner/ctfx/.venv/bin/uvicorn ctfx.app:app --host 0.0.0.0 --port 9001
Restart=on-failure
RestartSec=5

# Rootless docker: de user-demon moet draaien voordat de app containers start.
ExecStartPre=/usr/bin/docker info

[Install]
WantedBy=multi-user.target
```

Er is geen nginx-sidecar en geen install-script: de app luistert zelf op
poort 9001 en TLS/reverse-proxy loopt via nginx op de host.

### Na een launch: flags geinitializeerd?

Elke keer dat een challenge voor een team start, voert de orchestrator
`/opt/challenge/scripts/init_flags.sh` uit in de container met de 10 team-
specifieke flags op stdin (één per regel). Dat script vervangt de placeholder-
tokens die in het image gebakken zitten — zonder die stap is de puzzle niet
oplosbaar.

De orchestrator kent drie uitkomsten:

| Situatie | Wat er gebeurt |
|---|---|
| Script bestaat niet (exit 127) | Stil genegeerd: dit image heeft geen flag-ladder, er is niets te doen. |
| Minder of meer dan 10 flags in de DB | De orchestrator voert het script *niet* uit en meldt dat het image er 10 verwacht — het script zou de input sowieso weigeren. |
| Script draait maar geeft een foutcode | Waarschuwing op het admin-scherm: `WEB-01: flags not initialised in cyberrange-web-01-team01 — …` |

**De launch faalt nooit op een init-fout.** De container draait gewoon en de
speler krijgt zijn webterminal; de operator ziet de waarschuwing en kan
handmatig ingrijpen. Dat is bewust: een onoplosbare challenge is erg, maar een
platform dat weigert te starten is erger.

Om te controleren of een team z'n flags heeft, tik je in de VM:

```bash
docker exec cyberrange-web-01-team01 env | sort
sudo -u docker-runner docker exec cyberrange-web-01-team01 \
  sh -c 'ls -l /opt/challenge/'
```

Waar de flags landen hangt af van het image — `init_flags.sh` beslist dat. De
DB is de bron van waarheid voor *welke* waarden een team moet zien:

```sql
SELECT position, flag_value FROM flags
WHERE challenge_id = <id> AND team_id = <team> ORDER BY position;
```

Template-flags (`team_id IS NULL`) zijn de fallback voor een challenge die
nooit is gelanceerd; een launch schrijft altijd een verse ladder van 10 per
team.

### Deployen van CTFx op de VM

De app luistert zelf op poort 9001; TLS en de reverse-proxy lopen via nginx
op de host.

**1. Migraties draaien.** Revisie `0003_flag_ladders` voegt de flag-ladder-
kolommen toe (`uq_flag_slot`, `instances.launch_id`,
`submissions.challenge_id` + `attempt_value`, en maakt
`submissions.flag_id` nullable):

```bash
cd /home/docker-runner/ctfx
.venv/bin/alembic upgrade head
```

**2. App herstarten:**

```bash
sudo systemctl restart ctfx.service
```

**3. Functioneel nalopen** — in het admin-panel:

1. `/admin/challenges` — een challenge starten voor één team.
2. `/challenge/<code>/terminal` — de webterminal opent voor een teamlid.
3. Een flag insturen: de audit-log (`/admin/audit`) toont `challenge.submit`
   met `correct` of `wrong`.
4. `/admin/instances` — stoppen en herstarten laat de status kloppen.

Zie hieronder ["Na een launch"](#na-een-launch-flags-geinitializeerd) voor wat
er te doen is als `init_flags.sh` een fout meldt.

## Wat levert F6 op (migratie + decommission)

F6 levert twee dingen op: het **migratiescript** en het **cutover-runbook**.
De deployment zelf (nginx-switch, CTFd-containers stoppen) is uitgevoerd —
CTFx draait op de VM als `ctfx.service` op poort 9001, met nginx als
reverse-proxy. Het [runbook](../docs/09-decommission-ctfd.md) beschrijft de
stappen die zijn doorlopen en blijft bruikbaar voor een herhaling of een
andere omgeving.

### CTFd-daten migreren (`ctfx/migrate_from_ctfd.py`)

Eenmalig script dat historische CTFd-data naar CTFx kopieert. Het leest de
CTFd-database **read-only** en schrijft naar de CTFx-database:

| CTFd | CTFx | Opmerking |
|---|---|---|
| `users` | `users` | **passwords niet gemigreerd** (bcrypt → argon2id); users registreren zich opnieuw |
| `teams` | `teams` | verse invite codes |
| `users.team_id` + `teams.captain_id` | `memberships` | captain → `lead`, rest → `member` |
| `challenges` | `challenges` | code uit naam ("Web Exploitation 1" → `WEB-01`); `docker_image` handmatig aanvullen |
| `flags` | `flags` | |
| `solves` | `submissions` | `correct=True`, originele `created`-tijd |

Geen instances/notifications (F6 is data-only). Elke run schrijft één
`audit_log`-regel (`action = 'migration.ctfd'`).

```powershell
# 1. Dry-run (leest CTFd, print counts, schrijft niets):
python -m ctfx.migrate_from_ctfd --dry-run

# 2. Volledige migratie:
python -m ctfx.migrate_from_ctfd
```

Pas `--ctfd-url` aan als de CTFd-credentials afwijken van de default.
Wachtwoorden: **Option A** (default) — na de migratie kan niemand meer inloggen
met het oude CTFd-wachtwoord; gebruikers registreren zich opnieuw. Het
alternatief (Option B: bcrypt-hashes kopiëren + dual-verify in `auth.py`) staat
in de script-header en in het runbook.

Tests: `ctfx/tests/test_f6_migration.py` draait de hele keten end-to-end tegen
een fake CTFd-SQLite-bestand (geen echte CTFd-DB nodig).

## Migraties

| Actie | Commando (vanaf project-root) |
|---|---|
| Up-to-date brengen | `alembic upgrade head` |
| Nieuwe migratie na model-wijziging | `alembic revision --autogenerate -m "omschrijving"` |
| SQL laten printen i.p.v. uitvoeren | `alembic upgrade head --sql` |

> Wijzig **nooit** een tabel met handmatige SQL — pas `ctfx/models.py` aan
> en maak een migratie.

## Wat werkt al, wat nog niet

| Onderdeel | Status |
|---|---|
| Projectstructuur, models, migratie 0001 | ✅ F1 |
| Registratie/login/logout (basis) | ✅ F1 (basic) |
| Dashboard met mock-challenges | ✅ F1 (mock) — now real in F3 |
| Rollguard `@require_role("operator")` | ✅ F1 |
| Volledige registratie + teamflow (invite codes, team-uitnodigingen) | ✅ F2 |
| Challenges-CRUD, catalogus, flag-submission, scoreboard | ✅ F3 |
| Orchestrator (Docker aan/uit per team) | ✅ F4 |
| Webterminal (docker exec als teamlid) | ✅ F5 |
| Notificaties (SSE) + audit-UI | ✅ F5 |
| CTFd-migratiescript + decommission-runbook | ✅ F6 |
| Docker-deployment / nginx-cutover | ✅ gedeployed (ctfx.service poort 9001, nginx → cyberrange.ctf) |

## Development-richtlijnen

- Geen React/webpack/vite — server-side Jinja2 + HTMX.
- Comments only where the code needs clarification; student-friendly style.
- Geheime gegevens staan in `.env` (gitignored), nooit in code.
- Deploy draait op de VM (ctfx.service); dit scaffolding mag ook lokaal draaien — de VM is de bron van waarheid.