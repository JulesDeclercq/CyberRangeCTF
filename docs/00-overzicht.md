# Project 6 — Cyber Range & CTF

## Het idee

We bouwen een CTF-omgeving ("Capture The Flag") waarin studententeams live security-challenges oplossen — denk aan het analyseren van een aanval, het kraken van zwakke encryptie, of het achterhalen wat er is gebeurd via logboeken. Alles draait op een geïsoleerde VM binnen het schoolnetwerk (de "Smith-box" op Proxmox), zodat er geen enkele kans is dat iets naar buiten lekt of campusdiensten raakt.

 Studenten registreren zelf met hun schoolmail, krijgen automatisch een team, lossen challenges op via een webterminal in hun browser, en geven flags in op het platform. De operator (jules of simon) start en stopt challenges, bekijkt live status en scorebord, en heeft een noodstop paraat.

Het platform heet **CTFx**. Het is volledig op maat gebouwd (FastAPI) en heeft CTFd vervangen — zie het [architectuurdokument](08-architectuur-eigen-platform.md) voor de motivatie daarachter.

## Wie doet wat?

| Rol | Wie | Wat |
|---|---|---|
| **Spelers** | 12 studenten (4 teams × 3) | Registreren, lossen challenges op, geven flags in |
| **Operators** | jules + simon (+ docent voor acceptatie) | Starten/stoppen challenges, monitoren, noodstop |
| **Product owner** | Mathieu Leroy | Vereisten, planning, acceptatie |

## Spelregels

- Geen toegang tot Smith-beheer, andere teams, of campusdiensten.
- Geen echte credentials of persoonsgegevens in de omgeving.
- Alle tools uitsluitend binnen de goedgekeurde scope gebruiken.
- Bij twijfel of onverwacht gedrag: direct stoppen en de docent verwittigen.

## Wat valt eronder? (scope)

**Wel:** Debian 13 VM, rootless Docker, CTFx-platform, MariaDB, webshell (WebSocket/xterm.js), zes challenges, dynamische flags, automatische scoring, operator-paneel, monitoring, noodstop, reproduceerbare deploy, documentatie + acceptatietests.

**Niet:** Toegang tot publieke doelen of campusnetwerk, malware/persistence/C2 buiten de range, echte persoonsgegevens, challenges die internet nodig hebben tijdens exploitatie.

Deze scope moet vóór de buildfase schriftelijk goedgekeurd zijn. Zie de [projectfiche](01-projectfiche.md) voor de volledige versie.

## Doelstellingen

1. Volledige isolatie — geen escape naar host of campus.
2. Vier teams, elk met een eigen container en eigen webshell per speler.
3. Zes challenges over drie categorieën: web (×2), forensics (×2), cryptography (×2).
4. Zelfregistratie met vives-mail, dashboard, scorebord.
5. Webshell-terminal via de browser (WebSocket + xterm.js) — geen SSH.
6. Unieke, dynamische flags per team en per lancering.
7. Server-side scoring; geen duplicate-submissions.
8. Operator kan handmatig starten, stoppen, relaunchen.
9. Operator-paneel met live status, audit-log en noodstop.
10. Veilige infrastructuur met aantoonbare isolatie.
11. Volledig reproduceerbaar en resetbaar.

## Watleveren we op?

Een demo van maximaal 25 minuten (context, ontwerp, gebruikersflow, beheerflow, failure-scenario, overdracht), plus een bewijsdossier met: goedgekeurd charter, architectuur- en netwerkdiagrammen, resourcebudget, deploymentcode (zonder secrets), rollenmatrix, firewallregels, functionele acceptatietests, monitoring, back-up/herstelbewijs, runbooks, issues/beslissingslog, cleanupbewijs, threat model, challengecatalogus, draaiboek, geanonimiseerd incidentlog, feedbackanalyse en escape-testbewijs.

Alle spelers en operatoren werken uitsluitend via `https://cyberrange.ctf` — geen SSH, geen keys, geen ttyd.