# Runbook: incidenten

Bij een incident geldt één stopregel: **bij twijfel over de isolatie, direct noodstop**. Zie [noodstop.md](./noodstop.md) voor de procedures.

## Procedure

1. Operator registreert de melding (tijd, team, symptoom).
2. Operator bepaalt de ernst (zie tabel hieronder).
3. Indien nodig: de actieve challenge stoppen via het operator-paneel.
4. Bij een veiligheidsincident: noodstop uitvoeren.
5. Betrokken containers en logs veiligstellen (waar verantwoord).
6. Bij mogelijk hostcompromis: VM 650 upstream isoleren.
7. Verantwoordelijke beheerder informeren.
8. Incident onderzoeken.
9. Oorzaak en impact documenteren.
10. Omgeving pas heropenen na goedkeuring.

## Ernst

| Ernst | Definitie | Reactie |
|---|---|---|
| 1 | Opgemerkt, geen impact | Registeren |
| 2 | Impact op één team | Team informeren, corrigeren |
| 3 | Impact op meerdere teams / platform | Challenge stoppen |
| 4 | Veiligheidsincident (escape, compromission) | Noodstop + upstream isolatie |

## Verantwoordelijkheden

| Rol | Taak |
|---|---|
| Operator | Onmiddellijke operationele reactie |
| Infrastructure engineer (S. Moyaert) | Infrastructuur- en netwerkproblemen |
| Platform developer (J. Declercq) | CTFx-, challenge- en orchestratorproblemen |
| Product Owner (M. Leroy) | Communicatie, beslissing voortzetten of stoppen |

Na afloop: regel toevoegen aan [incidentlog](../deliverables/incidentlog-geanonimiseerd.md) binnen 24 uur.
