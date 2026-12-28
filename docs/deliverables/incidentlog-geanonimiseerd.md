# Incidentlog (geanonimiseerd)

Log van alle incidenten tijdens de projectperiode en het event. Geanonimiseerd: geen namen van studenten, geen plaintext flags, geen secrets. Teams worden aangeduid als Team A–D.

Proces: zie de incidentprocedure in [runbooks/incidenten.md](../runbooks/incidenten.md). Per incident één regel.

## Log

| # | Tijd | Ernst | Type | Omschrijving | Eigenaar | Actie | Status |
|---|---|---|---|---|---|---|---|
| 1 | | | | | | | Open/In onderzoek/Opgelost |

Ernst: 1 = opgemerkt, 2 = impact op één team, 3 = impact op meerdere teams/platform, 4 = veiligheidsincident (noodstop).

Type-voorbeeldwaarden: containeruitval, terminaltoegang, verkeerde container, CTFx-service, database, resource-uitputting, ongewenst verkeer, container escape, hostcompromis.

## Gebruik

- Vul na afloop van elk incident binnen 24 uur in.
- Secrets en persoonlijke data worden gemaaskeerd (bijv. `<red>`), nooit in deze tabel.
- De tabel wordt ongewijzigd aangeleverd als deel van de oplevering; aanvullende details komen in het operationeel rapport.
