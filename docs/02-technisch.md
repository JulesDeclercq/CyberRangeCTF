# 02 — Technische uitleg

Hoe de CyberRange-omgeving in elkaar zit: architectuur, componenten, isolatie en resources.

## Het geheel

```text
Internet/campus ──▶ VM 650 (10.20.238.211, Debian 13, 2 vCPU / 8 GB / 16 GB)
                     │
   ┌─────────────────┼───────────────────────────────────────────┐
   │  Nginx (TLS)    │  CTFx (:9001, localhost only)             │
   │  :443          ◀┤    ├─ MariaDB (:3306, localhost)          │
   │                 │  WebSocket-webshells (binnen CTFx-proces) │
   │                 │  docker-runner (rootless Docker)          │
   │                 │    ├─ 4× teamcontainer (leden als users)   │
   │                 │    └─ 6× challengecontainer (geen netwerk)│
   │                 │  Audit-log + monitoring                   │
   └─────────────────────────────────────────────────────────────┘
```

Alles draait op één VM. Nginx vangt verkeer op poort 443 (TLS) en proxy't door naar CTFx op poort 9001 (localhost-only). CTFx spreekt met MariaDB (ook localhost-only, poort 3306) en stuurt Docker-opdrachten naar de rootless Docker-daemon van gebruiker `docker-runner`.

## Poorten en toegang

| Poort | Dienst | Wie kan erbij? |
|---|---|---|
| 22 | SSH beheer | Alleen jules/simon/docker-runner — NOOIT voor studenten |
| 443 | Nginx → CTFx | Studenten via HTTPS (`cyberrange.ctf`) |
| 9001 | CTFx (FastAPI) | Alleen localhost — nooit bereikbaar van buiten |
| 3306 | MariaDB | Alleen localhost — nooit bereikbaar van buiten |

Curaçao: een student kan alleen maar bereiken wat Nginx doorstuurt. De Docker-socket, de database en de CTFx-API zelf zijn ontoegankelijk vanaf het netwerk.

## CTFx — het hart van het platform

Eén FastAPI-proces dat alle functionaliteit combineert. Geen aparte services, geen Redis, geen ttyd-sidecars.

### Authenticatie

Studenten registreren met hun `@student.vives.be`-adres (ander domein = geweigerd). Wachtwoorden worden gehasht met argon2id voor het platform, en tegelijk als `$6$` sha512-crypt opgeslagen voor container-login. Sessies lopen via signed cookies — geen JWT-tedoeberaar. Inloggen gaat via **e-mailadres + wachtwoord** (het username-veld wordt niet gebruikt bij login). Het CTFx-wachtwoord is tevens het terminalwachtwoord op de teamcontainer.

### Accounts en rollen

Drie rollen: `player`, `operator` (admin) en genest via memberships. Het account-schema is als volgt:

| Type | Voorbeeld | Rol | Team |
|---|---|---|---|
| Root-operator | `operator` / `operator@vives.be` | operator | — (geen team) |
| Admin-operators | `admin-jules`, `admin-simon` | operator | — (geen team) |
| Spelers | `player01team01` … `player03team04`, `player-jules`, `player-simon` | player | team01–team04 |

- **Naamgeving spelers:** template `player##team##` → `player01team01` = speler 01 van team01. Het e-mailadres is dan `player01.team01@student.vives.be`.
- Teams hebben maximaal **8** leden (`team_max_members = 8`).
- Nieuwe gebruikers registreren zichzelf of joinen via een invite-code; een operator kan rollen wijzigen en accounts verwijderen via `/admin/users`.

### Teams

Dynamisch, maximaal 8 leden per team. De operator maakt teams aan en deelt invite-codes; bij registratie zonder code landt de speler bij een open team of start hij/zij een eigen team (en wordt captain). In de praktijk: 4 teams van 3 (= 12 spelers), maar het platform schalt op naar meer.

### Challengecatalogus

Zes challenges, filterbaar op categorie (web, forensics, cryptography). Elke challenge heeft een beschrijving, een moeilijkheidsgraad en een webshell-knop.

### Orchestrator

Een module binnen CTFx (geen los proces) die de levenscyclus van challenge-instances beheert:

```text
IDLE → LAUNCHING → RUNNING → STOPPING → STOPPED
```

Bij een launch detection: team-lid-worden-detectie → Docker-container starten → teamleden als users aanmaken → flags genereren en injecteren. Bij een stop: container weghalen. Elke team/combinatie krijgt een eigen instantie op een geïsoleerd team-netwerk (`crange-teamNN`).

### Webterminal

De meest tastbare feature voor studenten: een WebSocket-bridge van browser naar `docker exec` → PTY. Frontend: xterm.js 5.5.0 met addon-fit. Elke speler opent zijn eigen terminal direct op de challenge-pagina — geen SSH, geen keys, geen poorten open.

### Scoring

Per challenge 10 flags (rungs 1–10). Punten = rungnnummer (flag 10 = 10 punten). Totaal maximaal 55 punten per team per challenge. Validatie is server-side: matching tegen de team-specifieke flagset, en duplicaten worden geweigerd. Na een relaunch zijn oude flags ongeldig.

### SSE-notificaties

Wanneer een challenge start, stopt of een error geeft, krijgt de browser een realtime update via Server-Sent Events. Niet zware websocket-polling, maar lichte SSE-streams.

### Audit-log

Elke operatie — launch, stop, submit, admin-actie — wordt gelogd met timestamp, gebruiker, actie en resultaat. Zichtbaar in het operator-paneel.

### Operator-paneel

Op `/admin` (na login als operator) ziet de operator live status van alle instanties, kan challenges starten/stoppen per team, het scorebord bekijken, de audit-log lezen, en de noodstop gebruiken.

## Flags

- Cryptografisch veilig gegenereerd (CSPRNG), formaat `flag{...}`.
- Per team een unieke ladder van 10 rungs; team-id + instance-id fungeren als zout.
- De flags komen uitsluitend in de bestemde challengecontainer terecht (niet in logs, niet in labels).
- Validatie: eerst matching tegen de team-specifieke set, daarna template-fallback.

## Container-hardening

Rootless Docker onder `docker-runner`. Elke challengecontainer draait met:

- Eigen team-netwerk (`crange-teamNN`) — ofwel `--network none` voor pure challenges.
- Geen internettoegang, geen privileged mode, minimale Linux capabilities, `no-new-privileges`.
- Read-only rootfilesystem; alleen `/tmp`beschrijfbaar.
- Resource-limieten: 512 MB RAM, 0.35 vCPU, PID-limiet 128.
- Geen Docker-socket, geen hostmounts.
- Reset = container weghalen en opnieuw bouwen uit het image met verse flags.

## Security in het kort

Het doel is volledige isolatie richting campusnetwerk. Concrete maatregelen:

- Default-deny firewall (nftables), forwarding uit, Smith-ACL's upstream.
- 13 gedocumenteerde dreigingen met bijbehorende mitigaties (zie [threat-model.md](deliverables/threat-model.md)).
- **Bekend restrisico:** we gebruiken rootless Docker in plaats van KVM-VM's, wat betekent dat de kernel gedeeld wordt. Een kernel-exploit zou theoretisch de host kunnen raken. Dit risico is formeel geaccepteerd — de VM zit in een geïsoleerd devbit-subnet en een eventuele breuk blijft daarbinnen. Mocht de school een hypervisor-grens eisen, dan volgt een herontwerp.

## Resources

| Component | Geheugen |
|---|---|
| Systeem (Debian + nginx) | ~1400 MB |
| 4× teamcontainers | 4 × 512 MB = 2048 MB |
| CTFx (FastAPI) | ~512 MB |
| MariaDB | ~512 MB |
| Monitoring | 256–512 MB |
| **Reservering** | 1500–2000 MB |

Totaal: ruim 6 GB bezet van de beschikbare 8 GB — comfortabel binnen het budget.

## Verdere uitleg

- Volledige installatie: [deployment/deploy.md](deployment/deploy.md)
- Korte installatieprocedure: [runbooks/installatie.md](runbooks/installatie.md)
- Architectuurdokument + build-beslissingen: [08-architectuur-eigen-platform.md](08-architectuur-eigen-platform.md)