# Runbook: noodstop

Onafhankelijke noodstop van de gehele run.

## Eigenschappen

- Afzonderlijke bevestiging (geen toevallige trigger).
- Toont **nooit** plaintext flags in de output.
- Werkt ook wanneer CTFx niet bereikbaar is (via `sudo systemctl stop ctfx`).

## Uitvoeren

1. Operator voert de noodstop uit via het operator-paneel: **Emergency stop** op het dashboard (`https://cyberrange.ctf/admin`) — die stopt en verwijdert álle draaiende containers tegelijk. Lukt dat niet (CTFx zelf down)? Via SSH: `sudo systemctl stop ctfx`.
2. Alle actieve challengecontainers worden gestopt en verwijderd.
3. Alle webshells zijn onbereikbaar.
4. CTFx gaat in emergency state; herstart niet automatisch.
5. Operator verifieert: geen challengecontainers actief, geen actieve webshells.
6. Incident registreren met ernst 4, zie [incidenten.md](./incidenten.md).

## Herstarten

Herstart alleen na:
- Incident afgehandeld en gedocumenteerd.
- [escape-testbewijs](../deliverables/escape-testbewijs.md) herbeoordeeld indien nodig.
- Goedkeuring van de Product Owner.

Zie daarna de herstelprocedure in [reset-en-herstel.md](./reset-en-herstel.md).
