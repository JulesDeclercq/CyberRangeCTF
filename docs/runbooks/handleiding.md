# Handleiding — CyberRange CTF

Werkinstructie voor alle drie de rollen: speler, operator en beheerder.

Het platform draait op **CTFx**. Spelers registreren met hun vives-mailadres, loggen in via `https://cyberrange.ctf`, lossen challenges op via de ingebouwde webshell-terminal en geven flags in op het platform. **Geen SSH, geen keys voor spelers.** Poort 22 blijft uitsluitend voor beheer (jules, simon, docker-runner).

---

## Deel A — Speler (deelnemer)

### 1. Registreren en inloggen

1. Open `https://cyberrange.ctf` in je browser.
2. Klik op **Register**.
3. Gebruik je **vives-e-mailadres** (`@student.vives.be`). Registratie met een ander domein wordt geweigerd — dat is een bewuste beperking.
4. Kies een wachtwoord. **Dit wachtwoord is ook je terminalwachtwoord** op je teamcontainer. Onthoud het goed; het kan niet worden teruggestuurd.
5. Log in met je e-mailadres + wachtwoord.

### 2. Team

- Teams worden tijdens de sessie aangemaakt en beheerd door de operator.
- Een team heeft een **captain** die het team kan beheren: leden uitnodigen, removals goedkeuren.
- Bij registratie zonder invite-code land je bij een open team (als er één is) of start je een eigen team — dan word jij de captain.
- Zie je nog geen challenges of team? Vraag de operator (jules of simon).

### 3. Challenges oplossen via de webshell

1. Open de challenge op het CTFx-dashboard.
2. Klik op de **Open terminal**-knop op de challenge-pagina. De webshell opent in een **nieuw browsertabblad**, zodat de challenge-pagina (beschrijving + flag-invoerveld) in het eerste tabblad open blijft.
3. Er opent een terminal in dat nieuwe tabblad (xterm.js via WebSocket). Je bent automatisch ingelogd als teamlid op de teamcontainer — je CTFx-gebruikersnaam en -wachtwoord.
4. Je werkbestanden staan in je thuismap op de container.
5. Los de challenge op via de terminal: bestanden analysen, processen checken, configuraties lezen, whatever nodig is. Wissel when needed naar het eerste tabblad om de flag in te vullen — de challenge-pagina blijft daar open.

### 4. Flags invoeren

1. Zoek de flag in de terminal (formaat: `flag{...}`).
2. Plak de flag in het invulveld op de challenge-pagina en klik op verzenden.
3. Correcte flag → punten. De rungs zijn genummerd (1–10); hogere rungs leveren meer punten op.
4. Foute flag? Geen penalty — gewoon opnieuw proberen.
5. Elke teamflag is uniek. Deel geen vlaggen met andere teams; dat wordt in de audit-log gedetecteerd.

### 5. Gedragsregels

- Sluit je webshell-netjes netjes af met `exit` — de sessie time-out anders vanzelf.
- Je hebt alleen toegang tot JE eigen teamcontainer. Anderen aanpakken is valsspelen.
- Bij twijfel of onverwacht gedrag: stop en vraag de operator.

---

## Deel B — Operator (wedstrijd beheren)

### 1. Operator-paneel openen

1. Open `https://cyberrange.ctf/admin` in je browser.
2. Log in met je operator-account. **Let op:** je logt in met je **e-mailadres**, niet met je gebruikersnaam.
3. Het paneel toont counts voor users, teams, challenges en running instanties, plus de tabs **Users**, **Teams**, **Challenges** en **Instances** (onderaan de pagina-koppeling).

### 2. Challenges beheren

Via het operator-paneel kun je per challenge:

| Actie | Wat doet het? |
|---|---|
| **Launch** (Instances-tab) | Kies één challenge + voor welke teams (alle teams of een selectie), dan launch. Elke team draait maximaal één challenge tegelijk — een nieuwe start swapt het andere instant van dat team. |
| **Launch all** | Start alle enabled challenges voor alle teams (volledige run). |
| **Stop** | Stop een instantie: container wordt gestopt én verwijderd. |
| **Check** | `docker inspect` → live status van één instantie. |
| **Emergency stop** (Dashboard) | Paniek-knop onderaan het startscherm: stopt en verwijdert **alle** draaiende containers tegelijk. |

Users beheren (rol wijzigen, verwijderen), teams aanmaken en invite-codes regenereren kan ook in het paneel. Flags invoeren voor een challenge kan via de challenge-editor.

### 3. Voorcontroles (pre-flight)

Voer deze checks uit vóórdat je een run start:

```bash
# VM-status
df -h /                      # minstens ~10 GB vrij
free -h                      # minstens ~1 GB beschikbaar

# CTFx bereikbaar?
curl -sk -o /dev/null -w '%{http_code}\n' https://cyberrange.ctf/   # 200

# CTFx-service actief?
systemctl is-active ctfx     # → active

# Health check
curl -s http://127.0.0.1:9001/healthz   # → {"status":"ok"}
```

De volledige 15-puntenchecklist staat in [deliverables/draaiboek.md](../deliverables/draaiboek.md).

### 4. Tijdens de wedstrijd monitoren

- De **Instances**-tab toont live status van alle instanties (running bovenaan, gestopt eronder).
- De **audit-log** (`/admin/audit`) toont wie wat heeft gedaan.
- Bij problemen: zie deel C (beheerder).

### 5. Stoppen en opruimen

- Via het operator-paneel: **Stop** op elke actieve instantie (Instances-tab). Voor een volledige reset: **Emergency stop** op de Dashboard-pagina.
- Controleer daarna dat alle instanties gestopt zijn in het paneel.
- Verifieer dat alle challengecontainers weg zijn.

### 6. Noodstop (killswitch)

Bij misbruik of een ernstige outage:

1. Stop alle challenges via het operator-paneel: **Emergency stop** (Dashboard) stopt en verwijdert alle draaiende containers tegelijk.
2. Lukt dat niet of is CTFx zelf down? Via SSH: `sudo systemctl stop ctfx` — dat stopt het volledige platform.
3. **Raak nooit** `/etc/shadow` of `/etc/passwd` aan via scripts. Wijzig wachtwoorden uitsluitend met `passwd` per gebruiker, of via het CTFx-platform.

> **Why:** in een eerder incident is `/etc/shadow` beschadigd door een scripted bulk-replace. Dit mag nooit opnieuw gebeuren.

---

## Deel C — Beheerder (VM-onderhoud)

### Standaardtaken

| Taak | Opdracht |
|---|---|
| CTFx herstarten | `sudo systemctl restart ctfx` |
| Logs bekijken | `journalctl -u ctfx -f` |
| nginx herstarten | `sudo nginx -t && sudo systemctl reload nginx` |
| nginx temp-rechten fixen | `sudo chown -R www-data:www-data /var/lib/nginx && sudo systemctl reload nginx` |
| Challenge-images her Bouwen | `cd ~/cyberrangectf && docker build -t cyberrangectf/web01:1.0 challenges/WEB-01` (herhaal per challenge) |

### Backups

Dagelijkse backup van de database:

```bash
mariadb-dump cyberrange > /var/backups/cyberrangectf/cyberrange-$(date +%Y%m%d).sql
```

Herstel:

```bash
mariadb cyberrange < /var/backups/cyberrangectf/cyberrange-JJJJJJJJ.sql
sudo systemctl restart ctfx
```

### docker-runner omgevingsvariabelen

Rootless Docker draait onder gebruiker `docker-runner`. Voor Docker-opdrachten vanaf de VM:

```bash
sudo -u docker-runner -H env \
  XDG_RUNTIME_DIR=/run/user/1002 \
  DOCKER_HOST=unix:///run/user/1002/docker.sock \
  docker ps -a
```