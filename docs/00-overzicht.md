# Project 6 — Cyber Range & CTF: overzicht

## Beschrijving

Dit project is een CTF-omgeving op de Proxmox Smith-box als labo-omgeving voor studenten. Deze omgeving is een geïsoleerd netwerkdomein waarin teams van studenten live security-challenges kunnen uitvoeren onder controle en monitoring van een docent/operator.

## Doelgroep & spelregels

- **Deelnemers:** Gericht op 12 studenten (vier teams van drie) te kunnen ondersteunen, elk met een eigen teamcontainer en per speler een eigen SSH-terminal.
- **Operators:** Docenten, en onszelf gedurende development, staan in voor het starten/stoppen van challenges, volgen van status, scores en incidenten, en bedienen van de kill switch.
- **Spelregels:** Spelers hebben geen toegang tot Smith-beheer, andere groepen, of campusdiensten; geen echte credentials of persoonsgegevens; alle tooling uitsluitend binnen de goedgekeurde scope; bij twijfel over rechten of onverwachte effecten buiten de range direct stoppen en de docent informeren.

## Scope

**Wél in scope:** Debian 13 VM, rootless Docker, CTFd, MariaDB en Redis, eigen controller, CTFd-plugin, SSH-gateway, zes challenges, dynamische flags, automatische scoring, operator-interface, automatische timer, monitoring en logging, de kill-switchprocedure, reproduceerbare deployment, en de documentatie met acceptatietests.

**Niet in scope:** Toegang tot publieke doelen of het campusnetwerk, malware/persistence/C2 buiten de range, echte persoonsgegevens, challenges met internettoegang tijdens exploitatie, en het gebruik van tools of instructies buiten het afgesproken evenement.

De volledige scope, doelgroep en spelregels moeten vóór de buildfase **schriftelijk goedgekeurd** worden. Zie de [projectfiche](01-projectfiche.md).

## Doelstellingen

1. Volledige isolatie van de CTF-omgeving.
2. Vier teams, drie spelers per team, elk team een eigen container.
3. Zes challenges over drie categorieën.
4. Centraal CTF-interface met registratie en scorebord.
5. Per speler een eigen terminal via SSH.
6. Unieke, dynamische flags per team en per lancering.
7. Automatische, server-side scoring.
8. Automatisch starten en stoppen van de CTF.
9. Operator-interface met status, scores en kill switch.
10. Veilige infrastructuur (geen escape naar host of campus).
11. Reproduceerbare, resetbare omgeving.

## Final Deliverable

De final deliverable omvat een demo van maximaal 25 minuten (context, ontwerp, gebruikersflow, beheerflow, failure scenario, overdracht) plus een bewijsdossier: goedgekeurd charter en scope, architectuur-/netwerkdiagrammen, VM-register en gemeten resourcebudget, deploymentcode zonder secrets, rollenmatrix en firewallregels, functionele acceptatietests en gebruikersfeedback, monitoring en logs, back-up- en herstelbewijs, runbooks, issues/PR's/beslissingslog en een cleanup- of overdrachtsplan. Projectspecifieke leverables: netwerk- en trustboundarydiagram, threat model, challengecatalogus, escape-testbewijs, draaiboek, geanonimiseerd incidentlog, feedbackanalyse en cleanupbewijs.