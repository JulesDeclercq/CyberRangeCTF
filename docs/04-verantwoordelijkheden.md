# 04 — Verantwoordelijkheden

Rollen en eigenaarschap per component.

## Rollen

| Lid | Rol | Korte omschrijving |
|---|---|---|
| Simon Moyaert | Developer | Proxmox/VM, Debian, rootless Docker, networking, firewall, isolatie, Docker kant van de VM |
| Jules Declercq | Developer | CTFx-platform, challenges, automatisering, orchestrator, webshell, documentatie, tests |
| Mathieu Leroy | Product Owner | Coördinatie, vereisten, planning, acceptatie, communicatie met developers |

## Componenteigenaarschap

**R** = Responsible (bouwt/onderhoudt), **C** = Consulted, **A** = Accountable.

| Onderdeel | Simon | Jules | Mathieu |
|---|---|---|---|
| Debian-host | R | C | A |
| Rootless Docker | R | C | A |
| Netwerksegmentatie | R | C | A |
| Firewall | R | C | A |
| CTFx-platform | C | R | A |
| Challengeontwikkeling | C | R | A |
| Flagvalidatie | C | R | A |
| Orchestrator | C | R | A |
| Webshell (WebSocket) | C | R | A |
| Monitoring | R | C | A |
| Documentatie | C | R | A |
| Test / audit | R | R | A |
| Productiegoedkeuring | C | C | A |

## Regels en praktische afspraken

- Elke kritieke component heeft een **primaire én secundaire eigenaar**.
- **Minimaal 2 leden** kunnen elke kernservice beheren en herstellen.
- Wekelijkse statusmeeting; issues krijgen eigenaar, deadline en acceptatiecriteria.
- Wijzigingen met productie-impact gaan via change management (zie [03-gebruik-en-incidenten.md](03-gebruik-en-incidenten.md)).