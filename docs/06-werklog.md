# 06 — Werklog

Log van wat er wanneer is gedaan.

## Notatie

- **Datum:** `DD-MM-JJJJ`.
- **Wat er gedaan is:** korte, feitelijke beschrijving (1–2 zinnen); voor technische detail: verwijzen naar commit, issue of testrapport.
- **Door wie:** teamlid(en).
- **Opmerkingen/bewijs:** link naar relevante artefact; incidenten krijgen een verwijzing naar het incidentrecord.

Nieuwe/meeste recente entries/logs **bovenaan** plaatsen.

## Logs

| Datum | Wat er gedaan is | Door wie | Opmerkingen / bewijs |
|---|---|---|---|
| 04-01-2027 | Challenge-ladders.md bijgewerkt: encoding-kolommen toegevoegd aan alle zes challenges (base64, hex, XOR met diverse sleutels). Operator-notes verrijkt met encoding-samenvatting per challenge. Documentation nu accuraat voor de nieuwe init-scripts. | Jules & Simon | docs/challenge-ladders.md; alle 60 rungs (6 challenges × 10 flags) gedocumenteerd. |
| 04-01-2027 | Ladder solvability probe uitgevoerd: alle 6 challenges geüpdatet met TESTFLAG-01..10, init-scripts geverifieerd (10/10 initialized per challenge), init_flags.sh perms gecontroleerd (700 root:root), encoding geverifieerd (geen plaintext flags greppbaar). | Jules & Simon | Probe-script: probe_all.sh + decode_verify.sh; 6/6 challenges OK; TESTFLAG search leverde 0 plaintext results op. |
| 03-01-2027 | Webshell opent nu in een nieuw browsertabblad: "Open terminal ↗" heeft `target="_blank"`, zodat de challenge-pagina (beschrijving + flag-invoerveld) in het eerste tabblad open blijft en de speler niet continu hoeft te wisselen. Docs (handleiding, gebruik, 03-gebruik) bijgewerkt. | Jules & Simon | `_instance_status.html` + `terminal.html`; end-to-end geverifieerd als speler (CRY-01): nieuw tabblad opent, origionele tab houdt flag-formulier. Templates naar VM gedeployed (backups bewaard). |
| 03-01-2027 | Docs-fase 2: alle runbooks (handleiding, gebruik, noodstop, reset-en-herstel, incidenten) + 02-technisch + 03-gebruik + draaiboek + README herzien zodat ze exact matchen met het huidige platform: `/operator`→`/admin`, poort 9001, account-schema, email-login, team-selectie bij launch, emergency stop op het dashboard. Veroude claims weg: 30-minuten timer, "relaunch"-knop, auto-start, "zonder wachtwoord". plaintext wachtwoord uit werklog gehaald. | Jules & Simon | docs/ + ctfx/README.md; grep-verify: geen veroude termen meer in docs/. |
| 02-01-2027 | Launch-fix + docs-sync: bug gevonden waarbij "selecteer teams" ALLE teams vereiste (JS zette `required` op elke checkbox); toggleTeams() vereenvoudigd, backend was altijd al correct. Docs bijgewerkt: `/operator`→`/admin` overal, poort 9001, container-wachtwoorden ($6$ via chpasswd -e), account-schema (operator/admin-*/player##team##), email-login. Orchestrator-docstring gerepareerd. | Jules & Simon | Playwright-repro bewijst fix (1 team aangevinkt → alleen die launched); 89 tests groen; tijdelijke bestanden opgeruimd. |
| 01-01-2027 | Grootste UI/UX-batch: shortcuts weg, rode knoppen gestyled, users-pagina (rol + delete + sortering), instances-pagina herzien (simpel launch-formulier, running bovenaan, check/stop even breed). Account-surgery: operator@vives.be (root), admin-jules/admin-simon (operators, geen team), player##team##-naamgeving (player01team01…player03team04), player-jules + player-simon toegevoegd aan team01, e2eplayer/student-jules verwijderd. | Jules & Simon | 17 users in DB; CRY-01 draait voor team01; live geverifieerd in browser. |
| 31-12-2026 | Emergency-stop bug opgelost: interne server error bij testen noodstop-knop — oorzaak onderzocht, fix deployed, platform terug opgestart. | Jules & Simon | ctfx.service herstart; emergency stop opnieuw getest. |
| 30-12-2026 | Documentatie opschoongemaakt: docs herleesbaar en accuraat gemaakt voor de huidige versie; volledige werklog bijgewerkt. | Jules & Simon | docs/ + ctfx/README.md. |
| 29-12-2026 | Team-selectie bij launch: backend + UI herzien; selectively launch (scope=select) werkt nu correct met losse team-checkboxes. | Jules | Orchestrator + instance_list.html. |
| 28-12-2026 | Volledige functionele audit uitgevoerd: 15/15 controles geslaagd — admin lifecycle (stop/relaunch/check) en speler webshell (alle 6 challenges opgelost via WebSocket-terminal). Flags geëxtraheerd en ingediend. | Jules & Simon | Audit-rapport: audit_full.py; 12 submissions accepted; 24/24 instances running. Scripts opgeruimd. |
| 28-12-2026 | Container password hashing geïmplementeerd: signup wachtwoord opgeslagen als argon2id (site) + $6$ sha512-crypt (container). verify_crypt_sha512 toegevoegd. E2E-verificatie op VM: shadow integrity behouden, hash matcht DB. | Jules | auth.py, test_container_password.py (5 tests). Deployed naar VM. |
| 28-12-2026 | Challenge images verrijkt met filler content, image rebuild en smoke-test. Flag scoring fix: submissions.challenge_id nu correct gezet. Relaunch regressie bewezen (oude flags geweigerd). | Jules & Simon | 6 images hergebouwd; scoring fix deployed. |
| 28-12-2026 | Flag-ladder migratie en tests: per team 10 rungs (1–10), punten = rungnnummer. team_max_members = 8. Init-script idempotency fixes. | Jules | 89 tests passing. flag_ladder migratie + tests. |
| 27-12-2026 | CTFx F1–F5 gebouwd: scaffolding, registratie/teams, challengecatalogus, orchestrator, webterminal/SSE/admin. 49/49 tests. UI herontwerp (clean, modern, VIVES-styling). Engelse vertaling van alle UI-tekst. | Jules | ctfx/ directory. F1–F5 sequentieel gebouwd via subagents. |
| 27-12-2026 | CTFx gedeployed naar VM: ctfx.service op poort 9001, MariaDB backend, nginx TLS cutoff. F6 cutover: CTFd decommission gestart. Eerste operator-account geregistreerd (later opgesplitst: root-operator `operator@vives.be`, admin-jules voor de eigen gebruiker). | Jules & Simon | ctfx.service draait; HTTPS 200 op cyberrange.ctf; rollback backups bewaard. |
| 27-12-2026 | CTFx architectuur gefinaliseerd: docs/08-architectuur-eigen-platform.md opgeschoond en 8 F0-beslissingen vastgelegd (CTFx naam, MariaDB, HTMX, invite-codes, shared flags, ad-hoc challenges, /bin/bash, re-register bij cutover). | Jules | Architectuur document 9 secties, F0 gemarkeerd als klaar. |
| 27-12-2026 | VM disk cleanup: 91% → 44% (8.0G free). simon orphan Docker data (3.4G) verwijderd, builder prune 3.08GB, system prune -af. Alle 8 images hergebouwd. GitHub comments geplaatst op issues #5 en #6. | Simon & Jules | Disk warning gewist; REBUILD-ALL-OK. |
| 23-12-2026 | VM change audit: simon/docker-runner actief 22–23/12. CTFd custom image hergebouwd, base:1.0 hergebouwd, launch.py en registration.py gewijzigd. Kernel update 6.12.121→122. Nieuwe gateway launcher. | Jules | Audit rapport: alle launches STOPPED; webshell installer nog geblokkeerd door ProtectSystem. |
| 23-12-2026 | Kritieke fixes: launch.py wachtwoord-lookup hersteld (hardcoded "passwd" regression), ReadWritePaths=/etc/nginx/conf.d toegevoegd aan controller service. Monitor.sh SSH-gateway spam gestopt. | Jules & Simon | launch.py.bak-20261227-passwdfix; controller herstart; healthz OK. |
| 18-12-2026 | Nginx truncation bug opgelost: /var/lib/nginx/proxy/* eigendom niemand:root → www-data:www-data. CSS/JS werden afgekapt (32–65KB i.p.v. 345KB). Fix: chown -R + reload. | Jules | verify-styling-browser: alle assets volledige grootte. |
| 18-12-2026 | Registratie hernoemd: CTFd-template fix, vives-domein whitelist, webshell E2E verificatie. Password persistence en sync fixes deployed. Handleiding.md aangemaakt (speler/operator/beheerder). | Jules & Simon | runbooks/handleiding.md; webshell-workflow bewezen. |
| 18-12-2026 | CTFd 3.8.1 → 3.8.9 upgrade. Docker-runner wachtwoord geroteerd (nieuw wachtwoord in de secrets-opslag). /etc/shadow integriteit geverifieerd (2194 bytes, md5 matcht backup, pwck clean). | Simon & Jules | CRLF-incident: PowerShell pipes stuurden \r, veroorzaakte schijnbare shadow-corruptie. Opgelost. |
| 12-12-2026 | Volledige analyse project + VM afgerond. Honest report met feedback en suggesties geleverd. 21 SQL todos aangemaakt. Plan goedgekeurd. | Jules & Simon | Analyse: CTFd-only richting, webshell, dynamische teams, schaalbaarheid. |
| 12-12-2026 | Phase 1 implementatie: backups, nginx cleanup, drift reconcile, volume pruning, wachtwoord rotatie (zie 18-12). Phase 2: CTFd upgrade gestart. | Simon & Jules | 10/21 todos done; ctfd-upgrade in_progress. |
| 22-11-2026 | Documentatie opgestart | Jules | Repostructuur geïnitialiseerd. Documentatie 00-07 toegevoegd. Eerste drafts van deliverables. |
| 20-11-2026 | Conceptueel testen | Simon & Jules | Verder werken met rootless Docker of KVM-VM? Technische haalbaarheid op basis van resource limitaties? In hoeverre kunnen we users limiteren en het project veilig en efficient opstellen? |
| 13-11-2026 | Development opstarten | Simon & Jules | Installatie van rootless Docker. Aanmaak van sudo users. |
| 13-11-2026 | Start van Project 6 | Mathieu Leroy | Simon en Jules worden aangeduid als het team om dit project te realiseren. |
| 13-11-2026 | Conceptuele uitwerking | Simon & Jules | Project wordt op basis van research en eigen kennis uitgewerkt. |
| 13-11-2026 | Goedkeuring concept | Mathieu Leroy | Conceptuele uitwerking wordt voorgelegd aan docent vooraleer development te starten. Goedgekeurd. |
| 13-11-2026 | Aanmaak VM 650 cyber-range-ctf | Simon | Aanmaak van de VM waarop project 6 zal draaien. Debian 13 met 2 CPUs, 8 GB RAM, 16 GB Storage |