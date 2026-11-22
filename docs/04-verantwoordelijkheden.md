# 04 — Verantwoordelijkheden

Rollen en eigenaarschap per component.

## Rollen

| Lid | Rol | Korte omschrijving |
|---|---|---|
| Simon Moyaert | Developer | Proxmox/VM, Debian, rootless Docker, networking, firewall, SSH-gateway, isolatie |
| Jules Declercq | Developer | CTFd, custom plugin, controller, dashboard, challenges, documentatie, tests |
| Mathieu Leroy | Product Owner | Coördinatie, vereisten, planning, acceptatie, communicatie met developers |

## Componenteigenaarschap

**R** = Responsible (bouwt/onderhoudt), **C** = Consulted, **A** = Accountable.

| Onderdeel | Simon | Jules | Mathieu |
|---|---|---|---|
| Debian-host | R | C | A |
| Rootless Docker | R | C | A |
| Netwerksegmentatie | R | C | A |
| Firewall | R | C | A |
| CTFd | C | R | A |
| CTFd-plugin | C | R | A |
| Challengeontwikkeling | C | R | A |
| Flagvalidatie | C | R | A |
| Controller | R | R | A |
| SSH-gateway | R | C | A |
| Monitoring | R | C | A |
| Documentatie | C | R | A |
| Dry-run | R | R | A |
| Productiegoedkeuring | C | C | A |

## Regels en praktische afspraken

- Elke kritieke component heeft een **primaire én secundaire eigenaar**.
- **Minimaal 2 leden** kunnen elke kernservice beheren en herstellen.
- Wekelijkse statusmeeting; issues krijgen eigenaar, deadline en acceptatiecriteria.
- Wijzigingen met productie-impact gaan via change management (zie [03-gebruik-en-incidenten.md](03-gebruik-en-incidenten.md)).