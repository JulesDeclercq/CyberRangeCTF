# 01 — Projectfiche

Korte officiële vereistenlijst van Project 6 — Cyber Range & CTF. Detail staat in [00-overzicht.md](00-overzicht.md); technische specificatie in [02-technisch.md](02-technisch.md).

## Identificatie

| Veld | Waarde |
|---|---|
| Project | Cyber Range CTF (Project 6) |
| Team | Simon Moyaert & Jules Declercq |
| Product Owner | Mathieu Leroy |
| Dev-periode | 13 november 2026 (week 7) – 18 december 2026 (week 12) |
| Infrastructuur | VM 650 (10.20.238.211) op Proxmox Smith-box |
| Platform | Debian 13, rootless Docker, CTFd, MariaDB, Redis, Nginx, SSH-gateway |

## Must-requirements

1. Afgescheiden CTF-omgeving op VM 650 (Debian 13), geïsoleerd van het campusnetwerk.
2. CTFd-platform via HTTPS met teamregistratie (4 teams × 3 studenten, CTFd registration via school-e-mail).
3. Persoonlijke, geïsoleerde terminal per student via SSH-gateway (poort 2222, public key).
4. Zes challenges (web ×2, forensics ×2, cryptography ×2), via Docker.
5. Maximaal één actieve challenge tegelijk, automatisch gestart door de controller.
6. Per launch unieke, cryptografisch veilige flags (10 per challenge, genummerd 1–10).
7. Server-side scoring via custom CTFd-plugin; geen dubbele punten; duplicate flags worden geweigerd.
8. Automatische stop na 30 minuten + handmatige stop door de operator.
9. Onafhankelijke noodstop (kill switch) die werkt zonder CTFd.
10. Herstart/reset van een challenge = destroy en rebuild van de containers met nieuwe flags.
11. Monitoring met drempelwaarden en incidentdraaiboek.

## Should-requirements

- Dashboard met live scores, resterende tijd en containerstatus.
- Back-up van alle blijvende configuratie (inclusief flag-HMAC-sleutel) buiten de VM, met getest herstel.
- Volledig reproduceerbare installatie via documentatie en deploymentbestanden.
- Gestructureerde logging van launches, stops, flags en incidenten.

## Could-requirements

- Uitgebreidere dreigingsanalyse (hypervisor-isolatie) indien vereist.
- Export van resultaten per team/student.
- Extra challenge-varianten of moeilijkheidsniveaus.

## Niet in scope

- Publieke of campusbrede bereikbaarheid van de CTF-omgeving.
- Toegang tot het campusnetwerk of tot Smith vanuit de challenge- of teamcontainers.
- Persoonsgegevensverwerking buiten CTFd-registratie (schoolaccount).
- Onderhoud van de omgeving buiten het afgesproken oplevermoment.
- Load op het gedeelde netwerk van Smith (alle tests blijven lokaal).

## Acceptatietests (samenvatting)

De volledige lijst van 30 criteria is opgenomen in de projectdocumentatie. Kernpunten:

| Categorie | Controle |
|---|---|
| Infrastructuur | Debian 13 op VM 650; resourcebudget gerespecteerd; rootless Docker zonder rootful daemon |
| Beperkingen | CPU-/geheugen-/PID-limieten aantoonbaar effectief (cgroup v2) |
| Platform | CTFd via HTTPS; registratie met schoolaccount; 4 teams × 3 unieke accounts |
| Terminals | Alle 12 studenten openen eigen terminal; teamleden delen container, niet Linux-identiteit |
| Challenges | 6 werkend; max. 1 tegelijk; 10 flags per challenge; unieke flags per launch |
| Scoring | Correcte punten; geen dubbele punten; oude flags geweigerd |
| Levenscyclus | Auto-stop na 30 min; handmatige stop; containers correct verwijderd |
| Isolatie | Challengecontainers zonder netwerk; teamisolatie getest; geen toegang tot Docker-socket |
| Veiligheid | Noodstop onafhankelijk van CTFd; monitoring actief; Smith-netwerkisolatie bevestigd |
| Robuustheid | Dry-run met 12 gebruikers geslaagd; back-up en herstel getest; shared-kernel-risico formeel aanvaard |

## Milestones

| Week | Milestone |
|---|---|
| 7 | Conceptuitwerking, regels, leerdoelen, risicokader. |
| 8 | Isolatieontwerp, veilige en gelimiteerde Dockeromgeving. |
| 9 | CTFd Platform en challengeprototypes. |
| 10 | Zes challenges, reset, monitoring, escape-tests, en runbooks. |
| 11 | Gesloten dry-run en fixes. |
| 12 | Goedgekeurde CTF of volledige simulatie, write-ups en cleanup. |