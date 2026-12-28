# Runbook: reset en herstel

Twee situaties, twee procedures. Reset is wanneer je gewoon opnieuw wilt beginnen met verse flags. Herstel is wanneer de VM of het platform zelf zwaar geleden heeft.

## Reset (destroy + rebuild)

Een reset vervangt de teamcontainers volledig. Per-team data en vlaggen worden niet overgenomen — de flags zijn eenmalig en worden opnieuw gegenereerd bij het herstarten.

1. Controleer de status via het operator-paneel (Instances-tab; alleen vanaf `RUNNING` of `FAILED`).
2. Controleer de definitieve scores die bewaard moeten blijven — die staan op het scorebord en worden apart gelogd.
3. Verwijder de teamcontainers via het operator-paneel (knop **Stop** per instantie, of **Emergency stop** op het dashboard voor alles tegelijk).
4. Start de challenges opnieuw via het launch-formulier (Instances-tab: kies de challenge + teams, dan **Launch** — verse per-team flags worden automatisch gegenereerd).
5. Controleer: instanties actief, isolatie intact, toegang per team.
6. Log de reset in de werklog.

## Herstel (bij VM-uitval of grotere fault)

Volledige herstelprocedure:

1. Herstel VM 650 of maak een vervangende VM volgens de goedgekeurde infrastructuurprocedure.
2. Installeer Debian 13.
3. Herstel de configuratie.
4. Installeer Rootless Docker.
5. Herstel de challengeimages of bouw ze opnieuw.
6. Herstel de CTFx-database (MariaDB-dump).
7. Herstel secrets via de beveiligde secretopslag.
8. Test de platformfunctionaliteit.
9. Voer een securitycontrole uit (zie [escape-testbewijs](../deliverables/escape-testbewijs.md)).
10. Open de omgeving pas opnieuw na formele goedkeuring.

Een hersteltest moet tijdens de projectperiode zijn uitgevoerd.

## Back-up en terugzetten

- Back-up van de CTFx-database per run en per grote wijziging.
- Locatie: buiten de VM.
- Een terugzettest behoort tot de acceptatiecriteria; resultaat vastleggen in de werklog.
