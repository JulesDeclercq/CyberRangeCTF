# 01 — Projectfiche

Korte officiële vereistenlijst van Project 6 — Cyber Range & CTF. Detail staat in [00-overzicht.md](00-overzicht.md); technische specificatie in [02-technisch.md](02-technisch.md).

## Identificatie

| Veld | Waarde |
|---|---|
| Project | Cyber Range CTF (Project 6) |
| Team | Simon Moyaert & Jules Declercq |
| Product Owner | Mathieu Leroy |
| Dev-periode | 13 november 2026 – 3 januari 2027 |
| Infrastructuur | VM 650 (10.20.238.211) op Proxmox Smith-box |
| Platform | Debian 13, rootless Docker, CTFx (FastAPI), MariaDB, Nginx |

## Must-requirements

1. Afgescheiden CTF-omgeving op VM 650 (Debian 13), geïsoleerd van het campusnetwerk.
2. CTFx-platform via HTTPS met zelfregistratie (school-e-mail), dynamische teams (max. 8 leden per team, doel: 4×3).
3. Persoonlijke, geïsoleerde webshell-terminal per student, bereikbaar via CTFx in de browser (WebSocket + xterm.js; geen SSH).
4. Zes challenges (web ×2, forensics ×2, cryptography ×2), via Docker.
5. Handmatig gestarte challenges door de operator (max. één tegelijk per team).
6. Per launch unieke, cryptografisch veilige flags (10 per challenge, genummerd 1–10).
7. Server-side scoring in CTFx; geen dubbele punten; duplicate flags worden geweigerd.
8. Handmatige stop door de operator.
9. Onafhankelijke noodstop (kill switch) in het CTFx operator-paneel.
10. Herstart/reset van een challenge = destroy en rebuild van de containers met nieuwe flags.
11. Monitoring met audit-log en statusoverzicht in het CTFx platform.

## Should-requirements

- Dashboard met live scores en containerstatus.
- Back-up van alle blijvende configuratie (inclusief flag-HMAC-sleutel) buiten de VM, met getest herstel.
- Volledig reproduceerbare installatie via documentatie en deploymentbestanden.
- Gestructureerde logging van launches, stops, flags en incidenten (audit-log in CTFx).

## Could-requirements

- Uitgebreidere dreigingsanalyse (hypervisor-isolatie) indien vereist.
- Export van resultaten per team/student.
- Extra challenge-varianten of moeilijkheidsniveaus.

## Niet in scope

- Publieke of campusbrede bereikbaarheid van de CTF-omgeving.
- Toegang tot het campusnetwerk of tot Smith vanuit de challenge- of teamcontainers.
- Persoonsgegevensverwerking buiten CTFx-registratie (schoolaccount).
- Onderhoud van de omgeving buiten het afgesproken oplevermoment.
- Load op het gedeelde netwerk van Smith (alle tests blijven lokaal).

## Acceptatietests (samenvatting)

De volledige lijst van 30 criteria is opgenomen in de projectdocumentatie. Kernpunten:

| Categorie | Controle |
|---|---|
| Infrastructuur | Debian 13 op VM 650; resourcebudget gerespecteerd; rootless Docker zonder rootful daemon |
| Beperkingen | CPU-/geheugen-/PID-limieten aantoonbaar effectief (cgroup v2) |
| Platform | CTFx via HTTPS; zelfregistratie met schoolaccount; dynamische teams (max. 8) |
| Terminals | Alle studenten openen eigen webshell via CTFx (WebSocket); teamleden delen container |
| Challenges | 6 werkend; max. 1 per team tegelijk; 10 flags per challenge; unieke flags per launch |
| Scoring | Correcte punten; geen dubbele punten; oude flags geweigerd |
| Levenscyclus | Handmatige start/stop door operator; containers correct verwijderd bij stop |
| Isolatie | Challengecontainers zonder netwerk; teamisolatie getest; geen toegang tot Docker-socket |
| Veiligheid | Noodstop in CTFx; audit-log actief; Smith-netwerkisolatie bevestigd |
| Robuustheid | Test met 12 gebruikers geslaagd; back-up en herstel getest; shared-kernel-risico formeel aanvaard |

## Milestones

| Week | Milestone |
|---|---|
| 7 | Conceptuitwerking, regels, leerdoelen, risicokader. |
| 8 | Isolatieontwerp, veilige en gelimiteerde Dockeromgeving. |
| 9 | Eerste CTF-platform (CTFd) en challengeprototypes. |
| 10 | Zes challenges, reset, monitoring, escape-tests, en runbooks. |
| 11 | Migratie naar CTFx-platform, eigen webshell, audit. |
| 12 | Goedgekeurde CTF of volledige simulatie, write-ups en cleanup. |