# 09 — CTFd Decommission Plan (F6)

> **Status:** ready to execute — prerequisites: CTFx F1–F6 verified (55 tests passing), migration script built and dry-run successful.
>
> **Doel:** vervang CTFd door CTFx, migreer historische data, stop CTFd-containers, monitor voor rollback-venster (1 week), verwijder daarna permanent.
>
> **Waarom:** zie `docs/08-architectuur-eigen-platform.md` §1.1 — CTFd kost disk-ruimte, onderhoud, en heeft architecturele beperkingen die CTFx oplost.

---

## 1. Prerequisites (vóór start)

- [ ] **CTFx F1–F6 compleet:** alle tests passing (`pytest ctfx/tests/ -q` → 55 passed)
- [ ] **CTFx database gemigreerd:** `alembic upgrade head` uitgevoerd, 9 tabellen bestaan in `ctfx` database
- [ ] **CTFd database bereikbaar:** `docker exec cyberrange-db mariadb -uctfd -p<password> ctfd` werkt (read-only query)
- [ ] **Migration script dry-run succesvol:**
  ```powershell
  cd CyberRangeCTF
  .venv-test\Scripts\python.exe -m ctfx.migrate_from_ctfd --dry-run
  ```
  Output toont counts voor users/teams/challenges/flags/solves — geen errors.
- [ ] **Nginx-config backing up:** `/etc/nginx/conf.d/cyberrange.conf` (of waar de upstream staat) gekopieerd naar `/etc/nginx/conf.d/cyberrange.conf.bak-$(date +%Y%m%d)`
- [ ] **Backup planning:** minimaal 1 week rollback-window (CTFd containers blijven draaien)
- [ ] **Operator-info:** wie voert de switch uit? backup-locatie? communicatie naar spelers (uitvalstijd ~5 min)?

---

## 2. Migration-run (CTFd → CTFx data)

**Tijdsraming:** buiten piekuren (avond/weekend), ~5 minuten downtime acceptabel.

### Stap 2.1 — Backup CTFd database (optioneel maar aanbevolen)

```powershell
# Op de VM (10.20.238.211):
docker exec cyberrange-db mariadb-dump -uctfd -p<password> ctfd > /backup/ctfd-backup-$(date +%Y%m%d-%H%M).sql
gzip /backup/ctfd-backup-*.sql
```

**Reden:** als migratie misgaat of rollback nodig is na 1 week, staat de data er nog.

### Stap 2.2 — Migration script draaien (dry-run eerst!)

```powershell
# 1. Dry-run (leest CTFd, print counts, schrijft niets):
python -m ctfx.migrate_from_ctfd --dry-run

# Controle: of de counts logisch zijn (~12 users, ~4 teams, ~6 challenges)?
# Zo ja: doorgaan. Zo nee: CTFd connection string checken in .env of script.

# 2. Volledige migratie (schrijft naar CTFx DB):
python -m ctfx.migrate_from_ctfd

# Output moet zijn:
#   Migrated X users, Y teams, Z challenges, W submissions
#   [WARNING] Users must re-register (passwords not migrated - Option A)
```

**Wat er gebeurt:**
- **users:** geïmporteerd met `password_hash=""` (moet re-registreren — Option A)
- **teams:** nieuwe invite codes gegenereerd (oude codes niet meer geldig)
- **challenges:** codes automatisch gegenereerd uit namen ("Web Exploitation 1" → "WEB-01")
- **flags + solves:** FK-mapping challenge_id → flag_id → submissions (correct=True)
- **audit_log:** entry "CTFd migration completed" toegevoegd

**Wat er NIET gebeurt:**
- Instances (live containers) — F6 is data-only; CTFx starts containers handmatig via `/admin/instances`
- Notifications — schone lei voor CTFx
- CTFd-internal metadata (user fields beyond email/username)

### Stap 2.3 — Verificatie (direct na migratie)

```sql
-- Op MariaDB (via docker exec of mysql-cli):
-- CTFx users:
SELECT COUNT(*) FROM ctfx.users;  -- Moet matchen met CTFd users (min 1)

-- CTFx teams + memberships:
SELECT COUNT(*) FROM ctfx.teams;
SELECT COUNT(*) FROM ctfx.memberships;  -- Moet matchen met CTFd users.team_id IS NOT NULL

-- CTFx challenges + flags:
SELECT COUNT(*) FROM ctfx.challenges;
SELECT COUNT(*) FROM ctfx.flags;

-- CTFx submissions:
SELECT COUNT(*) FROM ctfx.submissions;  -- Moet matchen met CTFd solves

-- Audit log entry:
SELECT * FROM ctfx.audit_log WHERE action = 'migration.ctfd' ORDER BY created_at DESC LIMIT 1;
```

**Check:** rows > 0 voor alle tabellen? Audit entry aanwezig? Zo ja: doorgaan. Zo nee: rollback naar backup of migration script debuggen.

---

## 3. Nginx-upstream switch (CTFd → CTFx)

**Downtime:** ~30 seconden (nginx reload).

### Stap 3.1 — nginx-config aanpassen

```powershell
# Backup (als nog niet gedaan in stap 1):
sudo cp /etc/nginx/conf.d/cyberrange.conf /etc/nginx/conf.d/cyberrange.conf.bak-$(date +%Y%m%d)

# Edit upstream (voorbeeld):
sudo nano /etc/nginx/conf.d/cyberrange.conf
```

**Verandering:**
```nginx
# OUD (CTFd):
upstream cyberrange {
    server 127.0.0.1:8000;  # CTFd draait op poort 8000
}

# NIEUW (CTFx):
upstream cyberrange {
    server 127.0.0.1:9001;  # CTFx draait op poort 9001
}
```

**Of** als het een `proxy_pass` is in een server block:
```nginx
location / {
    # OUD: proxy_pass http://127.0.0.1:8000;
    # NIEUW:
    proxy_pass http://127.0.0.1:9001;
}
```

### Stap 3.2 — nginx config checken + reload

```powershell
# Syntax check (moet "ok" zeggen):
sudo nginx -t

# Reload (geen downtime):
sudo systemctl reload nginx

# Of:
sudo nginx -s reload
```

**Test:** open `https://cyberrange.ctf` in browser — moet CTFx tonen (login page, niet CTFd).

### Stap 3.3 — CTFx service starten (als nog niet draait)

```powershell
# Op de VM:
sudo systemctl start ctfx.service
sudo systemctl status ctfx.service  # Moet "active (running)" zijn

# Of handmatig (voor debug):
cd /home/docker-runner/ctfx
.venv/bin/uvicorn ctfx.app:app --host 0.0.0.0 --port 9001
```

**Log check:** `sudo journalctl -u ctfx.service -f` — geen errors?

---

## 4. Test na switch

### Stap 4.1 — Functionele test

- [ ] **Login werkend:** registreer nieuwe test-account (`test@vives.be`), login werkt
- [ ] **Challenges zichtbaar:** ga naar `/challenges`, zie gemigreerde challenges (WEB-01, FOR-01, ...)
- [ ] **Scoreboard-historie:** ga naar `/scoreboard`, zie historische solves (van gemigreerde submissions)
- [ ] **Submit test:** submit een flag (uit `ctfx.flags` tabel), moet "correct" feedback geven
- [ ] **Webterminal (F5):** start een instance via `/admin/instances`, open terminal — moet werken (docker exec)
- [ ] **Admin panel:** login als operator, ga naar `/admin` — audit log toont migratie entry

### Stap 4.2 — Monitoring (eerste uur)

```powershell
# CTFx logs volgen:
sudo journalctl -u ctfx.service -f

# nginx access logs:
sudo tail -f /var/log/nginx/access.log

# MariaDB queries:
sudo tail -f /var/log/mysql/error.log  # Errors only
```

**Alert bij:**
- 500 errors in logs
- Database connection failures
- Docker launch failures (als instances gestart worden)

---

## 5. CTFd stillen (na 1 week monitoring)

**Wacht minimaal 1 week** na switch om CTFd draaiend te houden voor rollback.

Na 1 week (indien geen problemen):

### Stap 5.1 — CTFd container stoppen (niet verwijderen!)

```powershell
# Stop CTFd web container:
docker stop cyberrange-ctfd

# (Optioneel) Redis container ook:
docker stop cyberrange-redis

# MariaDB container blijft draaien (shared met CTFx):
# docker ps | grep cyberrange-db  # Moest nog steeds "Up" zijn
```

**Rollback mogelijk:** `docker start cyberrange-ctfd` + nginx-upstream terugzetten.

### Stap 5.2 — Na definitieve goedkeuring (2 weken?)

```powershell
# Verwijder CTFd containers:
docker rm cyberrange-ctfd
docker rm cyberrange-redis  # Indien aanwezig

# Verwijder CTFd image:
docker rmi cyberrange/ctfd:latest  # Of welke tag ook gebruikt

# (Optioneel) Verwijder CTFd volumes:
# LET OP: alleen als CTFd-data niet meer nodig is
docker volume ls | grep ctfd
docker volume rm <ctfd-volume-name>

# Backup nog steeds beschikbaar:
ls -lh /backup/ctfd-backup-*.sql.gz
```

**Disk-winst:** ~1.5 GB (images + volumes) — zie arch doc §7.

---

## 6. Cleanup (oude scripts/config)

Na decommission:

- [ ] **Verwijder webshell-install scripts:**
  ```powershell
  sudo rm /usr/local/bin/cyberrangectf-webshell-install
  sudo rm /etc/nginx/conf.d/webshell-upstreams.inc  # Sidecar upstreams
  ```

- [ ] **Verwijder sudoers-entries:**
  ```powershell
  sudo rm /etc/sudoers.d/cyberrangectf
  ```

- [ ] **Verwijder password-sync scripts:**
  ```powershell
  sudo rm /usr/local/sbin/cyberrangectf-sync-password.sh
  ```

- [ ] **Verwijder oude nginx dynamic-upstream-logica** (indien nog aanwezig)

- [ ] **Archief:** kopieer alle verwijderde scripts naar `/backup/decommissioned-scripts-$(date +%Y%m%d)/` voor referentie

**Reden:** voorkomt verwarring; documentatie in arch doc §5 verwijst naar deze list.

---

## 7. Rollback-plan

**Scenario:** Critical bug in CTFx na switch, rollback nodig binnen 1 week.

### Stap 7.1 — nginx-upstream terugzetten

```powershell
# Restore backup:
sudo cp /etc/nginx/conf.d/cyberrange.conf.bak-<date> /etc/nginx/conf.d/cyberrange.conf

# Reload:
sudo nginx -t && sudo systemctl reload nginx
```

### Stap 7.2 — CTFd container herstarten

```powershell
docker start cyberrange-ctfd
docker start cyberrange-redis  # Indien gestopt
```

### Stap 7.3 — CTFx service stoppen (optioneel)

```powershell
sudo systemctl stop ctfx.service
sudo systemctl disable ctfx.service  # Voorkom auto-start
```

### Stap 7.4 — Data rollback (indien nodig)

Als CTFx database corrupted is:

```powershell
# Restore CTFd backup:
gunzip /backup/ctfd-backup-<date>.sql.gz
docker exec -i cyberrange-db mariadb -uctfd -p<password> ctfd < /backup/ctfd-backup-<date>.sql

# Verwijder CTFx database (indien nodig):
docker exec cyberrange-db mariadb -uroot -p<root-pass> -e "DROP DATABASE ctfx;"
```

**Test:** `https://cyberrange.ctf` moet weer CTFd tonen.

---

## 8. Verificatie checklist (definitief)

Na alle stappen:

- [ ] **CTFx database:** row counts matchen CTFd (users, teams, challenges, flags, submissions)
- [ ] **Alle challenges zichtbaar** in CTFx catalogus (`/challenges`)
- [ ] **Scoreboard toont historische solves** (van gemigreerde submissions)
- [ ] **Users kunnen re-registreren** (nieuwe accounts werken; oude accounts moeten nieuwe wachtwoord kiezen)
- [ ] **WebSocket terminal werkt** voor gelanceerde instances (docker exec als teamlid)
- [ ] **Admin panel accessible** (`/admin`, `/admin/challenges`, `/admin/audit`)
- [ ] **nginx serving CTFx** op poort 9001 (niet 8000)
- [ ] **DNS nog steeds wijst naar VM** (`cyberrange.ctf` → 10.20.238.211)
- [ ] **MariaDB draait** (shared tussen CTFd en CTFx — CTFd database blijft voor rollback)
- [ ] **Audit log entry** aanwezig: "CTFd migration completed" (`/admin/audit`)
- [ ] **Logs clean:** geen errors in `journalctl -u ctfx.service` of nginx logs
- [ ] **1 week monitoring voltooid** zonder critical issues
- [ ] **Backups available:** CTFd dump + nginx config backups opslaglocatie bevestigd

---

## 9. Communication plan

**Voor switch:**
- Info aan operators/docent: wenstijdvenster, verwachte downtime (~5 min)
- Info aan spelers: "Platform upgrade op <datum> — nieuwe login vereist (passwords niet gemigreerd)"

**Na switch:**
- Bevestiging: "CTFx live — registreer je opnieuw op https://cyberrange.ctf"
- Support-kanaal: waar melden spelers problemen? (ticket, Teams-kanaal, ...)

**Na 1 week:**
- Aankondiging: "CTFd offline — CTFx is permanent platform"
- Archive: oude CTFd-data beschikbaar in `/backup/` voor 3 maanden

---

## 10. Post-decommission

Na successful deploy:

- [ ] **Update docs:** `README.md`, `docs/02-technisch.md` — verwijzen naar CTFx als primary platform
- [ ] **Update roadmap:** F6 afgerond, marks in `docs/05-planning.md`
- [ ] **Worklog:** vastleggen in `docs/06-werklog.md` — "Dec 2026: CTFd → CTFx switch voltooid"
- [ ] **Evaluatie:** inputs voor `docs/07-evaluatie.md` — wat werkte, wat niet, lessen geleerd
- [ ] **Monitor disk usage:** `df -h` — bevestig ~1.5 GB winst

---

## Appendix A: Migration script output voorbeeld

```
======================================================================
CTFx F6 — CTFd Data Migration
======================================================================

[1/3] Reading CTFd data...
  [OK] Users: 12
  [OK] Teams: 4
  [OK] Memberships: 12
  [OK] Challenges: 6
  [OK] Flags: 6
  [OK] Solves: 47

[2/3] Writing to CTFx...

[3/3] Migration complete!

Summary:
  Migrated 12 users (must re-register — passwords not copied)
  Migrated 4 teams (new invite codes generated)
  Migrated 12 memberships
  Migrated 6 challenges (codes generated from names)
  Migrated 6 flags
  Migrated 47 submissions (marked correct=True)

[WARNING] Users must re-register (passwords not migrated - Option A)
   Docker image mappings need manual review in /admin/challenges.

Next steps:
  1. Verify row counts match CTFd
  2. Update nginx upstream: 127.0.0.1:8000 -> 127.0.0.1:9001
  3. Reload nginx: nginx -t && systemctl reload nginx
  4. Test: open https://cyberrange.ctf, verify CTFx loads
  5. See docs/09-decommission-ctfd.md for full checklist
```

---

## Appendix B: Troubleshooting

**Problem:** Migration script faalt met "Can't connect to CTFd database"
- **Fix:** Check `--ctfd-url` parameter; default is `mysql+aiomysql://ctfd:ctfd@127.0.0.1:3306/ctfd`. Pas aan als CTFd credentials anders zijn.

**Problem:** Na switch, nginx geeft 502 Bad Gateway
- **Fix:** CTFx service draait niet? `sudo systemctl start ctfx.service`. Of poort 9001 bezet? `sudo lsof -i :9001`.

**Problem:** Users kunnen niet inloggen na migratie
- **Fix:** Verwacht — passwords niet gemigreerd (Option A). Users moeten re-registreren met nieuw wachtwoord.

**Problem:** Scoreboard leeg na migratie
- **Fix:** Check of submissions tabel rows heeft: `SELECT COUNT(*) FROM ctfx.submissions;`. Zo 0: migration script draaien met verbose output.

**Problem:** Webterminal werkt niet
- **Fix:** Docker instance moet gestart zijn via `/admin/instances`. Check `docker ps` — moet `cyberrange-<code>-<team>` zien. Logs: `sudo journalctl -u ctfx.service`.

---

**Einde document.** Vragen? Contact operator of zie `docs/08-architectuur-eigen-platform.md` voor architectuur-context.