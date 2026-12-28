# Cleanupbewijs

Bewijs dat de omgeving na afloop van de run/event volledig is opgeruimd. Te bevestigen door de operator én de developers.

## Controles

| # | Controle | Bewijs / commando | Resultaat |
|---|---|---|---|
| 1 | Alle challengecontainers verwijderd | `docker container ls -a` leeg (alleen platform) | |
| 2 | Platformservice gestopt (noodzakelijk) | CTFx-service gestopt; data bewaard | |
| 3 | Webshell-toegang opgeschoond | Geen actieve WebSocket-sessies | |
| 4 | Per-team data verwijderd | Tijdelijke bestanden en tmpfs geleegd | |
| 5 | Definitieve scores gearchiveerd | Export bewaard op veilige locatie | |
| 6 | Back-up van noodzakelijke gegevens | Back-uplocatie + tijdstip genoteerd | |
| 7 | Geanonimiseerde statistieken geëxporteerd | Exportbestand aangeleverd | |
| 8 | Secrets niet in logs/containers aanwezig | Log-scan op plaintext: negatief | |
| 9 | Opslag binnen limiet | Gebruik < drempel | |
| 10 | Eventuele incidenten gedocumenteerd | Incidentlog aangevuld | |

Een lege kolom betekent: controle niet uitgevoerd. Alle controlepunten moeten `PASS` zijn vóórdat de run als afgerond wordt geboekt in [06-werklog.md](../06-werklog.md).
