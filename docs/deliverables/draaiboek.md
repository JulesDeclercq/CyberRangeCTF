# Operationeel draaiboek

Dit is het complete draaiboek voor een CTF-run. Korte versie voor de dagelijkse loop staat in [../03-gebruik-en-incidenten.md](../03-gebruik-en-incidenten.md#32-draaiboek-voor-een-run); incidenten: [runbooks/incidenten.md](../runbooks/incidenten.md); noodstop: [runbooks/noodstop.md](../runbooks/noodstop.md).

## Voor de start (15 controlepunten)

| # | Controle | Status |
|---|---|---|
| 1 | VM 650 actief en gezond | ☐ |
| 2 | Docker (rootless) beschikbaar | ☐ |
| 3 | CTFx bereikbaar op localhost:9001 | ☐ |
| 4 | MariaDB draait | ☐ |
| 5 | Nginx serveert op :443 | ☐ |
| 6 | Webshell (WebSocket) werkend via CTFx | ☐ |
| 7 | CTFx-service actief, healthz OK | ☐ |
| 8 | nftables: alleen `:443`, `:22` (beheer) open | ☐ |
| 9 | Netwerkisolatie: `--network none` op challengeimages | ☐ |
| 10 | Beschikbare opslag > drempel | ☐ |
| 11 | Teams op CTFx aangemaakt en accounts geregistreerd (vives-mail) | ☐ |
| 12 | Zes challengeimages aanwezig en getest | ☐ |
| 13 | Volledige dry-run geslaagd | ☐ |
| 14 | Noodstop getest | ☐ |
| 15 | Back-up van CTFx-database | ☐ |

Alleen na `PASS` op alle 15 mag de run starten.

## Tijdens de run

Operator:
1. Start de geselecteerde challenge via het operator-paneel (`https://cyberrange.ctf/admin`).
2. Controleer dat de verwachte teaminstanties actief zijn (één per gekozen team).
3. Controleer dat alle studenten een webshell-knop zien op de challenge-pagina en kunnen inloggen.
4. Volg de scores (live scoreboard).
5. Volg de technische waarschuwingen (audit-log in operator-paneel).
6. Grijp in bij incidenten (zie incidentrunbook).
7. Stopt de challenge bij noodstop of wanneer de run voorbij is.

## Na afloop

1. Stop de actieve challenge via het operator-paneel.
2. Controleer dat alle challengecontainers verwijderd zijn.
3. Controleer de definitieve scores.
4. Maak een back-up van de noodzakelijke gegevens.
5. Exporteer geanonimiseerde operationele statistieken.
6. Verwerk de feedback (zie [feedbackanalyse.md](./feedbackanalyse.md)).
7. Controleer de opslag.
8. Ruim tijdelijke gegevens op.
9. Documenteer eventuele incidenten (zie [incidentlog-geanonimiseerd.md](./incidentlog-geanonimiseerd.md)).
10. Onderteken [cleanupbewijs.md](./cleanupbewijs.md).
