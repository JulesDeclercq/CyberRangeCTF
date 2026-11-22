# 02 — Technische uitleg

Compacte technische beschrijving van de CyberRangeCTF-omgeving.

## Architectuur

```
Internet/campus ──> VM 650 (10.20.238.211, Debian 13, 2 vCPU / 8 GB / 16 GB)
                     │
   ┌─────────────────┼───────────────────────────────────────────┐
   │  Nginx (TLS)    │  CTFd (:8000, localhost)                  │
   │  :443          ◄┤    └─ MariaDB (:3307, localhost)          │
   │                 │    └─ Redis (localhost)                  │
   │                 │  Controller / CCS (Python, :9000 local)   │
   │                 │  SSH-gateway (:2222)                     │
   │                 │    └─ forced-command dispatcher          │
   │                 │  docker-runner (rootless Docker)         │
   │                 │    ├─ 4× teamcontainer (player1/2/3)     │
   │                 │    └─ 6× challengecontainer (geen netw.) │
   │                 │  Monitoring + noodstop                   │
   └─────────────────────────────────────────────────────────────┘
```

## Ports en toegang

| Poort | Dienst | Toegankelijkheid |
|---|---|---|
| 22 | SSH beheer | Alleen administratie (beperkt) |
| 443 | Nginx → CTFd | Studenten (HTTPS) |
| 2222 | SSH-gateway | Studenten (public key per teamlid) |
| 8000 | CTFd | Alleen localhost |
| 9000 | Controller-API | Alleen localhost |
| 3307 | MariaDB | Alleen localhost |

MariaDB, Redis en de Docker-socket zijn nooit rechtstreeks bereikbaar voor studenten.

## Componenten

### CTFd
- Team Mode, teamgrootte 3, 4 teams.
- Custom plugin: één challenge met 10 individuele, gewogen flag-inleveringen; validatie uitsluitend server-side.
- Aparte solve-records met unieke database-constraints (geen dubbele punten).

### Controller
Launch Manager, Instance Manager, Flag Manager, Access Manager, Timer, Cleanup Manager, Health Manager, Emergency Manager, Audit Manager.

Lifecycle: `IDLE → PREPARING → RUNNING → STOPPING → CLEANUP → STOPPED`, met `FAILED` en `EMERGENCY_STOP` als uitvalpunten.

- **Start (12 stappen):** voor elke fout tijdens het starten wordt de volledige launch afgebroken en opgeschopt.
- **Stop (8 stappen):** containers verwerpen, flags invalideren, SSH-toegang intrekken, logboeken sluiten.

### Flags
- Cryptografisch veilig gegenereerd (veilige RNG), formaat `CTF{random}`.
- HMAC-sleutel is het enige geheim en staat **nooit** in Git.
- Platte flags komen uitsluitend terecht in de bestemde challengecontainer.
- Validatie: 6 controles (format, HMAC, behorendheid aan challenge/launch, verval, dubbelheid, identiteit), daarna atoom: validatie + solve-record.
- 10 flags per challenge, genummerd 1–10; punten = nummer; max. 55 punten per team.

### SSH-gateway
- Poort 2222, alleen public keys, geen wachtwoorden, geen root, geen agent- of TCP/X11-forwarding.
- Forced-command dispatcher: elke sessie wordt automatisch naar de container van het eigen team geleid.
- Teamleden delen de container maar niet de Linux-identiteit (player1/2/3).

### Container hardening
Rootless Docker onder `docker-runner`. Elke container:
- Geen netwerk (`--network none`) voor challengecontainers.
- Geen privileged mode, minimale capabilities, `no-new-privileges`.
- Alleen-lezen rootfilesystem, `/tmp` schrijfbaar.
- 512 MB RAM, 0.35 vCPU, PID-limiet 128.
- Geen toegang tot de Docker-socket of host-montages.
- Reset = container verwijderen en herbouwen uit het image met nieuwe flags.

## Veiligheid

Doel: volledige afsluiting van de CTF-omgeving ten opzichte van het campusnetwerk.

- Default-deny firewall (nftables), forwarding uitgeschakeld, Smith-ACLs upstream.
- 13 dreigingen met mitigaties (o.a. container escape, netwerkdoorspoor, flag-lek via logs, resource-exhaustie, Docker-socket-toegang).
- **Bekend rest risico:** Vanwege de gelimiteerde en gedeelde resources wordt er geopteerd voor een rootless Docker setup in plaats van een industrie-standaard KVM-VM setup. Rootless Docker deelt de kernel van de host. Een kernel-exploit kan de host beïnvloeden. Dit risico wordt formeel beoordeeld en aanvaard; indien de school een hypervisor-grens eist, volgt een herontwerp.

## Resources

| Geheugen | Toewijzing |
|---|---|
| 1400 MB | Systeem |
| 4 × 512 MB | Teamcontainers |
| 768 MB | CTFd |
| 512 MB | MariaDB |
| 128 MB | Redis |
| 256 MB | Nginx/SSH/controller |
| 256–512 MB | Monitoring |
| 1500–2000 MB | Reservering |

## Installatie

Volledige uitwerking met configuratie: [deployment/deploy.md](deployment/deploy.md); korte procedure: [runbooks/installatie.md](runbooks/installatie.md).

1. Vereisten en prerequisites (Debian 13, resources, toegang).
2. Debian-basis en hardening.
3. Firewall (nftables).
4. Rootless Docker (`docker-runner`).
5. CTFd + MariaDB + Redis achter Nginx (TLS).
6. SSH-gateway en dispatcher.
7. Controller als systemd-service.
8. Zes geteste challenge-images.
9. Monitoring + noodstop-test.