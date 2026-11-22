# CyberRangeCTF — Project 6: Cyber Range CTF

**Netwerk Experience 2026–2027**

## Wat is dit project?

Dit project is een CTF-omgeving op de Proxmox Smith-box als labo-omgeving voor studenten. Deze omgeving is een geïsoleerd netwerkdomein waarin teams van studenten live security-challenges kunnen uitvoeren onder volledige controle en monitoring van een lector/operator.

De omgeving bestaat uit drie hoofdcomponenten:

1. **CTF-platform** — CTFd met een custom plugin voor multi-flag-challenges, bereikbaar via HTTPS op het devbit-netwerk met teamregistratie.
2. **Geïsoleerde terminaltoegang** — SSH-gateway die elke student automatisch in de container van zijn eigen team plaatst.
3. **CyberRange Controller** — Python-service die challenges lanceert, unieke flags genereert, de tijd bijhoudt, scoort, opschoont en via een noodstop onmiddellijk kan stoppen.

Alle challenges draaien in afgesloten containers: geen netwerk, minimale rechten, strenge resource-limits, en volledig herstelbaar via reset.

## Repositorystructuur

```
.
├── README.md
├── docs/
│   ├── 00-overzicht.md              ← projectdoel, scope, goals, mijlpalen
│   ├── 01-projectfiche.md           ← vereisten, acceptatietests, milestones
│   ├── 02-technisch.md              ← technische uitleg (architectuur, componenten, security)
│   ├── 03-gebruik-en-incidenten.md  ← gebruik, draaiboek, incidenten, changes, herstel
│   ├── 04-verantwoordelijkheden.md  ← rollen en componenteigenaarschap
│   ├── 05-planning.md               ← milestones week 7–12
│   ├── 06-werklog.md                ← log van uitgevoerde werkzaamheden
│   ├── 07-evaluatie.md              ← beoordelingsdomeinen en eindoplevering
│   ├── deliverables/                ← documenten deliverables TBA
│   │   ├── netwerk-en-trustboundarydiagram.md
│   │   ├── threat-model.md
│   │   ├── challengecatalogus.md
│   │   ├── escape-testbewijs.md
│   │   ├── incidentlog-geanonimiseerd.md
│   │   ├── feedbackanalyse.md
│   │   ├── cleanupbewijs.md
│   │   └── draaiboek.md
│   ├── deployment/                  ← deployment instructies TBA
│   │   └── deploy.md
│   └── runbooks/                    ← runbook instructies TBA
│       ├── installatie.md
│       ├── gebruik.md
│       ├── incidenten.md
│       ├── noodstop.md
│       └── reset-en-herstel.md
├── project/
```