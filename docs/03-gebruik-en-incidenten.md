# 03 — Gebruik & incidenten

Hoe de omgeving wordt gebruikt (studenten en operator) en wat we doen bij incidenten. Uitgewerkte runbooks: [runbooks/](runbooks/); volledige draaiboek: [deliverables/draaiboek.md](deliverables/draaiboek.md).

## Gebruik door studenten

1. Registratie via CTFd met het school-e-mail.
2. Eigen public SSH-key doorgeven aan de operator.
3. Via de SSH-gateway (poort 2222) een eigen terminal openen; de sessie wordt automatisch gekoppeld aan de container van het eigen team.
4. Challenges via CTFd; flags worden server-side gevalideerd.

Studenten krijgen **nooit** toegang tot: de Docker-socket, CTFd- of database-poorten, het campusnetwerk, of de containers van andere teams.

## Gebruik door de operator

De operator-interface biedt:

- **Start/stop** van een challenge-launch (max. één tegelijk).
- **Resterende tijd** en **live scores** per team.
- **Status** van alle containers per team en per challenge.
- **Waarschuwingen** (monitoring drempelwaarden).
- **Noodstop (kill switch)** met aparte bevestiging — werkt onafhankelijk van CTFd.

De interface toont nooit plaintext-flags.

### Draaiboek

De volledige 15-puntenchecklist staat in [deliverables/draaiboek.md](deliverables/draaiboek.md).

**Vóór de start:** VM en resources ok; back-up recent; challenge-images aanwezig; SSH-keys van alle 12 spelers geconfigureerd; CTFd-teams geregistreerd; monitoring actief; noodstop getest; incidentcontact bereikbaar; Smith-ACLs bevestigd.

**Tijdens:** launches via de controller starten en volgen; waarschuwingen in de gaten houden; bewust van incidenten.

**Na afloop:** verifiëren dat alle tijdelijke containers verwijderd zijn; SSH-toegangen intrekken; back-up maken; logboeken archiveren; evaluatie starten.

## Testen

- **Functioneel:** registratie, terminals, flags, scoring, lifecycle, reset.
- **Veiligheid:** 10 controles (isolatie, geen netwerk, resource-limieten, Docker-socket onbereikbaar, oude flags geweigerd, ...).
- **Verplicht:** volledige dry-run met 12 gelijktijdige spelers.
- **Reset-test:** challenge herstarten en verifiëren dat nieuwe flags gelden en oude worden geweigerd.
- **Noodstop-test:** kill switch activeren terwijl een launch draait.

## Incidenten

### Stopregel

Bij mogelijke impact op **Smith, andere groepen, het campusnetwerk of persoonsgegevens**: risicovolle actie onmiddellijk stoppen, impact beperken zonder bewijs te wissen, en **onmiddellijk de docent of het noodcontact verwittigen**. Niet wachten op oorzakenonderzoek.

### Incidentprocedure

Uitgewerkt runbook: [runbooks/incidenten.md](runbooks/incidenten.md); noodstop: [runbooks/noodstop.md](runbooks/noodstop.md); geanonimiseerde log: [deliverables/incidentlog-geanonimiseerd.md](deliverables/incidentlog-geanonimiseerd.md).

1. **Detectie** — wat is er opgemerkt?
2. **Impact** — welke gebruikers, services of netwerken zijn getroffen?
3. **Oorzaak** — vermoedelijke of bewezen oorzaak.
4. **Tijdelijke oplossing** — impact beperken.
5. **Definitieve oplossing** — wat wordt aangepast?
6. **Preventie** — hoe vermijden we herhaling?
7. **Post-mortem** — wat hebben we geleerd? (systeemverbetering, geen schulddocument)

Per incident wordt vastgelegd: tijdlijn, ernstniveau, communicatie en eigenaar van vervolgacties. Bewijs (logs, screenshots, metingen) wordt bewaard; secrets worden gemaaskeerd.

### Verantwoordelijkheid bij incidenten

| Rol | Taak |
|---|---|
| Operator | Directe reactie: stop, noodstop, communicatie naar spelers |
| Developers | Incident onderzoeken en patchen |

## Change management

Een change request is verplicht zodra een wijziging merkbare productie-impact kan hebben of de grens van de groep overschrijdt (o.a.: netwerk/firewall, resources boven budget, publieke bereikbaarheid, persoonsgegevens, destructieve acties, belastende tests).

Statussen: `draft → requested → approved/rejected → implemented / rolled back`. **Stilte is geen goedkeuring**; mondeling akkoord wordt schriftelijk bevestigd. Na uitvoering: start/eindtijd, afwijkingen, metingen en testresultaten noteren en pas sluiten nadat de service stabiel is.

## Back-up en herstel

- **Wat wordt meegenomen:** configuratie, challenge-images, controller, CTFd-gegevens, flag-HMAC-sleutel en CTFd-secret.
- **Wat niet:** actieve (tijdelijke) containers.
- **Waar:** buiten de VM.
- Herstelprocedure omvat 10 stappen; een **restore-test is verplicht** vóór oplevering.