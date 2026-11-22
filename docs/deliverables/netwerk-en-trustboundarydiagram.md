# Netwerk- en trustboundarydiagram

## Topologie

```
Campusnetwerk
│
├── Beheernetwerk ................................ Admin (SSH :22, uitdrukkelijk geautoriseerd)
│
└── Devbit-subnet (geïsoleerd)
        │
        └── Proxmox-hypervisor
              |
              └──Smith-box VM
                  |
                  │  trustboundary: hypervisor-isolatie
                  └── VM 650 — Debian 13 — 10.20.238.211
                          │
      trustboundary: nftables (default deny, expliciete rules)
        │
        ├── :443   Nginx → CTFd (localhost:8000)          [extern via campus/teambanden]
        ├── :2222  SSH-gateway → controller → teamcontainer [extern via public key]
        ├── :22    alleen beheernetwerk
        │
        ├── localhost-only: 8000 CTFd, 9000 controller-API, 3307 MariaDB
        │
        └── rootless Docker-omgeving (gebruiker docker-runner)
              ├── platform: CTFd, MariaDB, Redis, controller
              └── challenges: 4 containers (één per team)
                   trustboundary: --network none, no privileged, minimal caps,
                   no-new-privileges, read-only root FS, geen hostmounts/sockets
```

## Trustboundaries

| Boundary | Beschrijving | Bescherming |
|---|---|---|
| Campus → devbit-subnet | Studenten bereiken de range via het gescheiden devbit-subnet | Subnetisolatie |
| Devbit → Proxmox & Smith-box | Toegang tot hypervisor | Hypervisor-isolatie, beheerauteursrecht |
| Proxmox & Smith-box → VM 650 | Gast-VM op hypervisor | Hypervisor-isolatie |
| Net → interne services | Alleen expliciet toegestane poorten | nftables default deny: `:443`, `:2222`, `:22` (beheer) |
| Extern → CTFd/DB/API | Niet direct bereikbaar | Binden op `127.0.0.1` |
| Student → platform | Via SSH-gateway | Public key authenticatie + forced command |
| Platform → teamcontainer | Enkel het eigen team | Access Manager, per-team toegangsbeheer |
| Team A → Team B | Geen kruistoegang | Separate containers, geen gedeeld netwerk |
| Challengecontainer → buiten | Geen netwerk, geen hosttoegang | `--network none`, geen privileged/caps/sockets/mounts |
| Rootless Docker → host | Geen privilege-escalaties | Gebruikerstoegang, `no-new-privileges`, gescheiden UID/GID-bereiken |

## Restrisico

Dit diagram toont de ontwerpboundaries. Het gedeelde kernel-restrisico en de formele acceptatie staan in [threat-model.md](./threat-model.md).
