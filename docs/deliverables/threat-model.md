# Threat model

Bedreigd object: de CyberRange op VM 650 op de Smith-box en de data van de vier teams.
Aanvallerprofiel: een student die de eigen toegangsrechten misbruikt of probeert te escaleren.

## Dreigingen, impact en maatregelen

| Dreiging | Mogelijke impact | Maatregel |
|---|---|---|
| Container escape | Toegang tot host, data van andere teams | `--network none`, geen privileged, minimale caps, `no-new-privileges`, read-only root FS |
| Docker-socket-misbruik | Hosttoegang via socket | Geen socket in challengecontainers |
| Forkbomb | Hostcrash via processen | PID-limiet 128 per container |
| CPU-uitputting | Platform onbruikbaar voor anderen | 0.35 vCPU per container |
| Geheugenuitputting | OOM, host onstabiel | 512 MB RAM per container |
| Schijfuitputting | Opslagvol, platform falen | Quota op tmpfs/volumes, disk-alert <15% |
| Cross-team access | Data van een ander team | Access Manager, per-team isolatie |
| Netwerkescape | Verkeer buiten eigen scope | `--network none` op challenges |
| Webshell-misbruik | Toegang buiten eigen terminal | WebSocket-webshell via CTFx, eigen teamlid-authenticatie, `su -` binnen eigen PID-namespace |
| Flag sharing | Scoreverderving | Per-team dynamische flags, 10 unieke per run |
| Dubbele submission | Onjuiste score | Deduplicatie bij submit |
| Controllercompromis | Volledige controle over environment | CTFx-service alleen op localhost, secrets buiten Git |
| Operatorfout | Onbedoelde blootstelling of dataverlies | Draaiboek, change management, noodstop |

## Gedeelde kernel — restrisico

De challengecontainers delen de kernel van VM 650. De hardening (geen netwerk, geen privileged, minimale caps, read-only root FS) beperkt de aanvals­oppervlakte, maar een kernelvulnerability kan theoretisch over de containergrens heen lopen.

**Formele acceptatie:** dit restrisico wordt bewust geaccepteerd. De range draait in een geïsoleerde VM binnen het devbit-subnet; een eventuele breuk blijft beperkt tot die VM, niet tot het campusnetwerk. De acceptatie wordt getekend vóór de eerste openbare run.

## Opvolging

Nieuwe dreigingen uit escape-tests of incidenten worden hier bijgewerkt en doorgetrokken naar de mitigatie in [deployment](../deployment/deploy.md) en de controles in [escape-testbewijs.md](./escape-testbewijs.md).
