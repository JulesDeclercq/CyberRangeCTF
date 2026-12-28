# CyberRangeCTF — Project 6: Cyber Range CTF

**Netwerk Experience — VIVES Hogeschool Brugge — 2026–2027**

## Wat dit is

Een CTF-platform dat draait op een geïsoleerde VM binnen het schoolnetwerk (Proxmox Smith-box), ontworpen voor teams van studenten die live security-challenges oplossen. Denk aan: een misconfigureerde webserver analyseren, een forensic case oplossen, een zwak crypto-pad kraken — alles via je browser, zonder SSH of externe toegang.

Het platform heet **CTFx**. Het is een maatwerk-oplossing (FastAPI + Jinja2 + HTMX) die het volledige cycle afdekt: zelfregistratie met je schoolmail, teamindeling, challengeoplossing via een ingebouwde webshell, automatische scoring, en een operator-paneel voor live monitoring.

## Waarom CTFx?

We startten met CTFd, maar dat bleek te zwaar, te kwetsbaar (issues zoals [#5](https://github.com/JulesDeclercq/CyberRangeCTF/issues/5), [#6](https://github.com/JulesDeclercq/CyberRangeCTF/issues/6)) en te veel rommel mee te brengen voor wat we gebruiken (< 10% van de features). CTFx vervangt het volledig — geen aparte controllers, geen ttyd-sidecars, geen Redis. Eén proces, één database, één webterminal per speler. Zie het [architectuurdokument](docs/08-architectuur-eigen-platform.md) voor de volledige motivatie.

## aan de slag

```bash
# VM-access (ontwikkelaars)
ssh jules@10.20.238.211

# Platform status
systemctl is-active ctfx
curl -s http://127.0.0.1:9001/healthz

# CTFx build draaien
cd ctfx && pip install -r requirements.txt && python -m uvicorn app:app --port 9001
```

Studenten openen gewoon `https://cyberrange.ctf` in hun browser, registreren met `@student.vives.be`, en zijn klaar.

## Repositoryindeling

```text
.
├── docs/                        # Alle projectdocumentatie
│   ├── 00-overzicht.md          # Scope, doelstellingen, deliverables
│   ├── 01-projectfiche.md       # Must/should/could-vereisten + acceptatietests
│   ├── 02-technisch.md          # Architectuur, componenten, security, resources
│   ├── 03-gebruik-en-incidenten.md  # Draaiboek, procedures, change management
│   ├── 04-verantwoordelijkheden.md  # RACI-matrix per component
│   ├── 05-planning.md           # Milestones week 7–12
│   ├── 06-werklog.md            # Chronologisch werklog
│   ├── 07-evaluatie.md          # Beoordelingsdomeinen + bewijsdossier
│   ├── 08-architectuur-eigen-platform.md  # Waarom CTFx, designs, F0-beslissingen
│   ├── 09-decommission-ctfd.md  # CTFd-afbouwplan (F6)
│   ├── challenge-ladders.md     # Operator-only: flaglocies per challenge
│   ├── deliverables/            # Bewijsdossier-documenten
│   ├── deployment/              # Negen-fase installatiegids
│   └── runbooks/                # Operationele procedures
├── ctfx/                        # CTFx-platform (actief)
├── migrations/                  # Alembic schema-migraties
├── project/                     # Challengebronnen (base + 6 challenges)
├── requirements.txt
├── alembic.ini
└── .env.example
```

## Documentatie-overzicht

| Document | Inhoud |
|---|---|
| [00-overzicht.md](docs/00-overzicht.md) | Projectscope, doelstellingen, final deliverable |
| [01-projectfiche.md](docs/01-projectfiche.md) | Vereisten, acceptatietests, milestones |
| [02-technisch.md](docs/02-technisch.md) | Architectuur, componenten, isolatie, resources |
| [03-gebruik-en-incidenten.md](docs/03-gebruik-en-incidenten.md) | Gebruik, draaiboek, incidenten, back-up |
| [04-verantwoordelijkheden.md](docs/04-verantwoordelijkheden.md) | Rollen en eigenaarschap (RACI) |
| [05-planning.md](docs/05-planning.md) | Weekplanning en risico's |
| [06-werklog.md](docs/06-werklog.md) | Chronologisch log van alles wat is gedaan |
| [07-evaluatie.md](docs/07-evaluatie.md) | Hoe beoordeeld wordt, wat geleverd moet worden |
| [08-architectuur-eigen-platform.md](docs/08-architectuur-eigen-platform.md) | Waarom CTFx, designs, build-fasen |
| [challenge-ladders.md](docs/challenge-ladders.md) | **Operator-only** — flaglocies per challenge |
| [deployment/deploy.md](docs/deployment/deploy.md) | Reproduceerbare installatie (9 fasen) |
| [runbooks/](docs/runbooks/) | Handleiding, noodstop, reset, incidenten |