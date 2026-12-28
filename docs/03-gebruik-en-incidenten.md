# 03 — Gebruik & incidenten

Hoe de omgeving wordt gebruikt en wat we doen als er iets misgaat.

## Hoe studenten de omgeving gebruiken

Het volledige proces voor een student:

1. **Registreren.** Open `https://cyberrange.ctf`, klik op Register, gebruik je `@student.vives.be`-adres. Kies een wachtwoord — dit wachtwoord wordt ook je terminalwachtwoord op je teamcontainer. Onthoud het goed; het kan niet worden teruggestuurd.
2. **Team.** De operator maakt teams aan en deelt invite-codes. Je wordt automatisch aan een team gekoppeld of sluit je aan via de code.
3. **Challenge openen.** Op het dashboard zie je de actieve challenges. Klik erop — je komt op de challenge-pagina met beschrijving, scoring en een webshell-knop.
4. **Webshell openen.** Klik op de **Open terminal**-knop. De webshell opent in een **nieuw browsertabblad** (xterm.js via WebSocket), zodat de challenge-pagina met beschrijving en flag-invoerveld in het eerste tabblad open blijft. Je bent automatisch ingelogd als teamlid op de teamcontainer.
5. **Flag invoeren.** Zodra je een flag vindt (`flag{...}`), plak je die in het invulveld op de challenge-pagina. Server-side validatie — correct = punten, fout = gewoon opnieuw proberen.

Studenten krijgen **nooit** toegang tot: de Docker-socket, CTFx- of database-poorten, het campusnetwerk, of de containers van andere teams. De enige-poort die openstaat is 443 (HTTPS) en die gaat via CTFx.

## Hoe de operator de omgeving gebruikt

Het operator-paneel (`https://cyberrange.ctf/admin`) biedt alles wat nodig is tijdens een run:

- **Start/stop** per challenge per team: op de Instances-tab kies je een challenge en selects je de teams (of laat je het voor alle teams draaien); **Stop** verwijdert een instantie. Op het dashboard staat **Emergency stop** — stopt álle containers tegelijk.
- **Live status** van alle teaminstanties: welke draaien, welke gestopt zijn, welke errors geven (Check-knop = `docker inspect`).
- **Scorebord** met real-time standing.
- **Audit-log** van elke operatie (wie wat wanneer deed).
- **Users en teams beheren**: rollen toekennen, accounts verwijderen, teams aanmaken,leden verplaatsen.

### Draaiboek

Voor een volledige CTF-runfollow je het [draaiboek](deliverables/draaiboek.md) met 15 controlepunten vóór de start. In het kort: VM gezond? Back-up recent? Beeldschermen? Noodstop getest? Accounts geregistreerd? Pas als alles `PASS` is mag je starten.

**Tijdens de run:** launch via het paneel (één challenge per team), check dat de instanties actief zijn, watch het scorebord, grijp in bij problemen.

**Na afloop:** stop alles, controleer dat containers weg zijn, maak een back-up, archiveer logs, verwerk feedback.

## Testen

We voeren verschillende tests uit om de betrouwbaarheid te garanderen:

- **Functioneel:** registratie, webshells, flag-submission, scoring, lifecycle (start/stop/relaunch), reset.
- **Veiligheid:** 10 controles — isolatie, geen netwerk, resource-limieten, Docker-socket onbereikbaar, oude flags geweigerd, cross-team-toegang geblokkeerd, noodstop werkt, etc.
- **Verplicht:** volledige dry-run met 12 gelijktijdige spelers.
- **Reset-test:** challenge herstarten → nieuwe flags geldig, oude geweigerd.
- **Noodstop-test:** kill switch activeren terwijl een launch actief is.

## Incidenten

### De stopregel

Bij twijfel over impact op Smith, andere groepen, campusnetwerk of persoonsgegevens: **stop onmiddellijk**, beperk de impact, wis geen bewijs, en verwittig direct de docent of het noodcontact. We wachten niet op oorzakenonderzoek — we handelen eerst.

### Incidentprocedure

De volledige procedure staat in [runbooks/incidenten.md](runbooks/incidenten.md). In het kort, zeven stappen:

1. **Detectie** — wat hebben we opgemerkt?
2. **Impact** — wie/wat is geraakt?
3. **Oorzaak** — wat is er gebeurd (vermoeden of bewezen)?
4. **Tijdelijke oplossing** — how to stoppen?
5. **Definitieve oplossing** — wat passen we aan?
6. **Preventie** — voorkomen we herhaling?
7. **Post-mortem** — wat hebben we geleerd?

Elk incident wordt vastgelegd met tijdlijn, ernst, communicatie en eigenaar van vervolgacties. Het geanonimiseerde log staat in [deliverables/incidentlog-geanonimiseerd.md](deliverables/incidentlog-geanonimiseerd.md).

### Wie doet wat?

| Rol | Taak |
|---|---|
| Operator | Directe reactie: noodstop, spelers informeren |
| Developers | Onderzoeken, patchen, herstel |
| Product Owner | Communicatie, besluit: doorgaan of stoppen |

## Change management

Elke wijziging die merkbare impact kan hebben op productie moet via change management. Dat geldt vooral voor: netwerk/firewall-wijzigingen, resources boven budget, publieke bereikbaarheid, persoonsgegevens, destructieve acties (zoals data-deleties), en belastende tests.

Statussen: `draft → requested → approved/rejected → implemented / rolled back`. **Stilte is geen goedkeuring** — mondeling akkoord wordt altijd schriftelijk bevestigd. Na uitvoering documenteren we start/eindtijd, afwijkingen, metingen en testresultaten. Pas sluiten als de service weer stabiel is.

## Back-up en herstel

**Wat meeneemen:** configuratie, challengeimages, CTFx-database (MariaDB-dump), flag-HMAC-sleutel.

**Wat niet meeneemen:** actieve (tijdelijke) containers — die zijn wegggooid bij een reset.

**Waar:** buiten de VM, op een veilige locatie.

De herstelprocedure bestaat uit 10 stappen (zie [runbooks/reset-en-herstel.md](runbooks/reset-en-herstel.md)). Een restore-test is verplicht vóór oplevering — we bewijzen dat herstel werkt, niet dat het zou moeten werken.