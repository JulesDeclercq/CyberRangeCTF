# Runbook: dagelijks gebruik

Korte gids voor de dagelijkse workflow — hoe studenten en operatoren de CyberRange gebruiken tijdens een sessie.

## Wat een student doet

1. Open CTFx: `https://cyberrange.ctf`.
2. Registreer met je vives-mailadres en wachtwoord, of log in als je al een account hebt.
3. Ga naar de actieve challenge op het dashboard.
4. Klik op de **Open terminal**-knop — de webshell opent in een **nieuw browsertabblad**, terwijl de challenge-pagina (met flag-invoerveld) in het eerste tabblad open blijft.
5. Los de challenge op via de webshell in het tweede tabblad.
6. Geef gevonden flags in op de challenge-pagina.
7. Score verschijnt live op het scorebord.

## Wat de operator doet

1. Doorloop het [draaiboek](../deliverables/draaiboek.md) — 15 controlepunten vóór de start.
2. Start de challenge via het operator-paneel: `https://cyberrange.ctf/admin` (Instances-tab: challenge + teams kiezen, dan **Launch**).
3. Verificeer: de verwachte instanties actief (één per gekozen team), alle studenten bereikbaar.
4. Volg scores en monitoring via het paneel.
5. Bij een incident: zie [incidenten.md](./incidenten.md).
6. Bij een noodgeval: zie [noodstop.md](./noodstop.md).
7. Na afloop: cleanup via de checklist in het [draaiboek](../deliverables/draaiboek.md#na-afloop).

## Reset

Een reset betekent: alle teamcontainers verwijderen en opnieuw starten met verse flags. De volledige procedure staat in [reset-en-herstel.md](./reset-en-herstel.md).
