# Challenge flag ladders — OPERATOR ONLY

> **Do not ship this file inside a challenge image and do not paste it into a
> CTFx challenge description.** Every ladder below names the exact location of
> every flag. The player-facing briefing in each challenge directory is
> deliberately spoiler-free; this file is the counterpart for whoever operates
> the range.

Flag number equals the points awarded to a team. Each challenge has 10 flags,
so a team that solves everything scores 55 per challenge (1+2+…+10).

All six challenges are seeded with `TeamScope.per_team`: every team gets its own
container and its own set of ten flags. Flags are placed by
`/opt/challenge/scripts/init_flags.sh <launch_id> <team_id>`, which reads ten
`CTF{...}` lines on stdin and writes `/run/ctf/init-report`.

---

## WEB-01 — Misconfigured Portal (Web, Beginner)

A legacy "IT portal" as it looks after a migration was postponed: source tree,
configuration, backups and git metadata all left on the server. The app does not
run (`--network none`); the team audits files like a pentester who just landed
on a host.

| # | Tier | Location | Encoding | Placeholder |
|---|------|----------|----------|-------------|
| 1 | basic | `.env.bak` in the webroot | base64 | `__BACKUP1__` |
| 2 | basic | `config/portal.ini` comment with the old password | base64 | `__DBPW2__` |
| 3 | basic | `.git/config` backup remote with a PAT in the URL | base64 | `__GITLAB3__` |
| 4 | application | `app/config.py` — internal key + SMTP password | base64 | `__SMTP4__` |
| 5 | application | `deploy/rollback-2025-09.sh` — password in an rsync line | base64 | `__ADMIN5__` |
| 6 | application | `data/portal.db` `users.notes` row for the ops bot | base64 | `__OPSNOTE6__` |
| 7 | combined | `logs/deploy-2025-09-30.log` — token in a pipeline line | base64 | `__TOKEN7__` |
| 8 | combined | `scripts/healthcheck.sh` — header carrying the key | base64 | `__KEY8__` |
| 9 | deep | `data/portal.db` `services` table, hidden service note | base64 | `__SVC9__` |
| 10 | deep | `[secretstore]` section appended to `config/portal.ini` by init | base64 | *(appended)* |

Notes for operators:

- All flags are **base64-encoded** — players must `base64 -d` to read them.
  The README tells them the values are base64.
- Flag 6 and 9 live in a SQLite database that init builds from
  `data/portal.db.sql`. There is no `sqlite3` CLI in the image; use
  `python3 -c "import sqlite3"`.
- Flag 10 is **appended** by the init script. If you add a `[secretstore]`
  section to the static `portal.ini`, init counts 9 and the launch is flagged.
- `docs/security-review-2025-07.md` (added filler) documents F-1 to F-5 and
  points at the same five findings without giving locations.

## WEB-02 — Broken Access Workflow (Web, Advanced)

ApprovalFlow: an internal approval system (Flask). The team audits the source and
the database contents to find the authorisation and workflow defects.

| # | Tier | Location | Encoding | Placeholder |
|---|------|----------|----------|-------------|
| 1 | basic | `docs/tickets-export.md` — hidden note on ticket TKT-2190 | base64 | `__T2190_1__` |
| 2 | basic | `app/app.py` — `secret_key` | base64 | `__SECRETKEY2__` |
| 3 | basic | `docs/workflow.md` — token explanation with an example token | base64 | `__TOKEX3__` |
| 4 | application | `data/approvalflow.db` `requests.purpose` | base64 | seeded via `app/seed.py` |
| 5 | application | `data/approvalflow.db` `approvals.note` | base64 | seeded via `app/seed.py` |
| 6 | application | `data/approvalflow.db` `sessions_tokens.note` | base64 | seeded via `app/seed.py` |
| 7 | combined | `logs/access-2025-11.log` + source — the login flaw path | base64 | `__LOGIN7__` |
| 8 | combined | `data/approvalflow.db` `users.note` for the admin account | base64 | seeded via `app/seed.py` |
| 9 | deep | `docs/review-2025-10.md` — reviewer note on the race | base64 | `__RACE9__` |
| 10 | deep | `data/approvalflow.db` `audit_log.event` | base64 | seeded via `app/seed.py` |

Notes for operators:

- All flags are **base64-encoded** — players must `base64 -d` to read them.
- The database is **built at launch** by `app/seed.py`, then patched by init.
  Do not commit a `data/approvalflow.db`.
- `app/seed.py` must keep exactly the five placeholders init expects; it is the
  only place flags 4, 5, 6, 8 and 10 come from.
- `docs/policy-approvals.md` (added filler) states which rules are enforced and
  which are not, which is the hint chain for flags 7 and 9.

## FOR-01 — Suspicious Timeline (Forensics, Beginner)

A server snapshot after an alert: auth and syslog files, a user's bash history,
package logs, a cron table, file timestamps and a small evidence directory. The
team reconstructs what happened and finds the flags in timing, metadata and
hidden lines.

| # | Tier | Location | Encoding | Placeholder |
|---|------|----------|----------|-------------|
| 1 | basic | `logs/auth.log` — successful sudo entry with an odd command | base64 | `__F1__` |
| 2 | basic | `home/jansen/.bash_history` — command with a flag argument | base64 | `__F2__` |
| 3 | basic | `evidence/notes.txt` — conventional note | hex | `__F3__` |
| 4 | application | `logs/syslog` — service start at an odd hour | base64 | `__F4__` |
| 5 | application | mtime of the backup archive vs. the date it claims | hex | `__F5__` |
| 6 | application | `logs/auth.log` — hidden line with a Unicode separator | base64 | `__F6__` |
| 7 | combined | clock skew between `syslog` and `auth.log`; the skew window | hex | `__F7__` |
| 8 | combined | `home/jansen/.bash_history` — hidden comment line | base64(reversed) | `__F8__` |
| 9 | deep | `evidence/core.tmp` — strings in a binary dump | XOR "coredump" | `__F9__` (binary) |
| 10 | deep | last line of `logs/auth.log`, base64 payload | base64 | `__F10B64__` |

Notes for operators:

- Flags use multiple encodings: base64 (F1, F2, F4, F6, F8, F10), hex (F3, F5, F7),
  and XOR "coredump" in a binary remnant (F9). Players must decode each rung.
- Init maps placeholders to paths in a Python dict and **silently skips missing
  files**. A typo in a path degrades to `initialized: 9`, not to a crash. Check
  the report after every launch.
- `__F9__` is a binary substitution (XOR-wrapped bytes) and `__F10B64__` receives
  the base64 of the flag, not the flag itself.
- `var/log/dpkg.log` and `etc/crontab` (added filler) carry the install and purge
  timestamps that flag 5 and the timeline reconstruction depend on.

## FOR-02 — Layered Evidence (Forensics, Intermediate)

An incident pack with layered artifacts: nested archives, image metadata, a
capture file and an analysis binary. Every layer reveals part of the story.

| # | Tier | Location | Encoding |
|---|------|----------|----------|
| 1 | basic | `evidence/outer.zip` → `inner.tar.gz` → `note.txt` | base64 inside nested archives |
| 2 | basic | `binaries/analytics` — `strings` cross-reference line | XOR "analytics3" |
| 3 | basic | `evidence/pcapng-capture` — option string `ctfnote` | hex of raw flag |
| 4 | application | `evidence/photo.jpg` — EXIF user comment | base64 in EXIF |
| 5 | application | `binaries/analytics` — `.note` section line | XOR "analytics3" |
| 6 | application | `evidence/xor-blob.bin` — XOR with `0x07` | XOR 0x07 |
| 7 | combined | `binaries/analytics` — coordinates line | XOR "analytics3" |
| 8 | combined | ZIP embedded in `binaries/analytics` → `vault_key.txt` | deflated ZIP (plaintext key) |
| 9 | deep | `evidence/restore-note.txt` — hex-wrapped with "restore9" | XOR "restore9" hex |
| 10 | deep | `evidence/vault.enc` — decoded with flag-8 key | XOR with flag-8 value |

Notes for operators:

- Flags are **layered and encoded**: nested archives with base64 inside (F1),
  XOR-wrapped strings in the binary (F2, F5, F7), hex in pcapng option (F3),
  base64 in EXIF (F4), XOR 0x07 (F6), deflated ZIP with plaintext key (F8),
  XOR "restore9" hex (F9), and vault XOR with F8 key (F10).
- **Everything** in `evidence/` and `binaries/` is generated at launch. The
  static tree only carries documentation, so adding filler files there is safe,
  but never add a file whose name init writes.
- The binary is a fake ELF with embedded strings and an embedded ZIP. It is
  evidence, not an exploitable target. `objdump`, `readelf` and `strings` are
  installed for it.
- `docs/toolchain.md` (added filler) lists what is and is not in the image,
  including the absent `unzip`, `binwalk` and `sqlite3` CLI.

## CRY-01 — Weak Key Exchange (Cryptography, Intermediate)

An ageing key-exchange service generated keys and nonces with a weak pattern.
The team identifies the pattern, reconstructs the keys and decrypts the blobs.

| # | Tier | Location | Encoding |
|---|------|----------|----------|
| 1 | basic | `material/keys.txt` — `primary:` line | XOR "vaultd3" hex |
| 2 | basic | `captures/blob01.enc` | XOR 0x2A |
| 3 | basic | `material/keys.txt` — `hex-seed:` line | XOR "vaultd3" hex |
| 4 | application | `captures/blob02.enc` | XOR hex-key bytes |
| 5 | application | `material/nonces.txt` — per-line | XOR rolling key (0x5A^i, 0xA3, i*7) |
| 6 | application | `captures/blob03.enc` | XOR "0x0004NONCE" |
| 7 | combined | `material/keys.txt` — `derived:` line | sha256 truncate (plaintext hash) |
| 8 | combined | `captures/blob04.enc` | gzip + XOR derived key |
| 9 | deep | `docs/session-note.md` — hex blob | XOR "d3handover" hex |
| 10 | deep | `captures/vault.enc` | XOR sha256(flag5+derived)[:12] |

Derivation as implemented: `hex_key = sha256(flag3)[:8]`,
`derived = sha256(flag5 + flag7)[:16]`,
`vault_key = sha256(flag5 + derived)[:12]`.

Notes for operators:

- All flags are **encoded** — no plaintext flag ever lands in a file a player
  can simply cat. Encodings: XOR "vaultd3" hex (F1, F3, F5), XOR 0x2A (F2),
  XOR hex-key bytes (F4), XOR "0x0004NONCE" (F6), gzip+XOR derived (F8),
  XOR "d3handover" hex (F9), XOR sha256-truncate (F10). F7 is the derived
  hash itself (plaintext hex).
- All blobs and both `material/` files are generated at launch. Do not add
  files named `keys.txt`, `nonces.txt`, `blob0*.enc` or `vault.enc`.
- `docs/key-schedule.md` (added filler) is the intended reading order and calls
  out the `blob02` decoy so teams do not stall on it.

## CRY-02 — Protocol Misuse (Cryptography, Advanced)

An application uses cryptographic primitives incorrectly: ECB mode, nonce reuse
and missing integrity checks. The team proves the weaknesses and decodes the
intercepts.

| # | Tier | Location | Encoding |
|---|------|----------|----------|
| 1 | basic | `artifacts/app-source.py` — `KEY_HEX` line | XOR "legacyecb" hex |
| 2 | basic | `artifacts/ecb-capture.bin` — repeating blocks | XOR "cry2ecb" hex inside ECB |
| 3 | basic | `artifacts/README-crypto.md` — review reference | base64 |
| 4 | application | `artifacts/nonce-reuse.log` — first ct | XOR keystream (nonce-derived) |
| 5 | application | `artifacts/nonce-reuse.log` — second ct | XOR keystream (nonce-derived) |
| 6 | application | `artifacts/signature-missing.bin` | XOR "sig3miss" hex |
| 7 | combined | `artifacts/padding-oracle.log` — `final:` line | XOR "pad0racle" hex |
| 8 | combined | `artifacts/ecb-reconstruct.txt` | base64 |
| 9 | deep | `artifacts/intermediate-source.txt` — `source-material:` | base64 |
| 10 | deep | `artifacts/master.enc` | XOR sha256(F4+F5)[:16] |

`intermediate.key = sha256(flag4 + flag5)[:16]`; `master.enc` is XORed with it.

Notes for operators:

- Flags are **encoded with multiple schemes**: XOR "legacyecb" hex (F1),
  XOR "cry2ecb" hex inside ECB blocks (F2), base64 (F3, F8, F9), XOR
  keystream from nonce (F4, F5), XOR "sig3miss" hex (F6), XOR "pad0racle"
  hex (F7), XOR sha256-truncate (F10).
- Every file in `artifacts/` is generated at launch. `docs/crypto-review.md`
  names the evidence for each finding but not the finding-to-file order.
- `intermediate.key` is intentionally world-readable inside the container; that
  is finding R-5, not a packaging bug.

---

## Rebuilding after a change

```bash
# on the VM, as docker-runner (rootless docker needs this environment)
export XDG_RUNTIME_DIR=/run/user/1002
export DOCKER_HOST=unix:///run/user/1002/docker.sock

cd ~/cyberrangectf
docker build -t cyberrangectf/base:1.0  challenges/base
docker build -t cyberrangectf/web01:1.0 challenges/WEB-01
# ... one per challenge; tags are lowercase, codes are not
```

Then verify the flag placement before declaring the challenge ready:

```bash
docker rm -f probe
docker run -d --name probe --network none cyberrangectf/web01:1.0 sleep infinity
for i in 01 02 03 04 05 06 07 08 09 10; do echo "TESTFLAG-$i"; done |
  docker exec -i probe /opt/challenge/scripts/init_flags.sh probe-1 team01
docker exec probe cat /run/ctf/init-report   # expect ok: true, initialized: 10
docker rm -f probe
```

Use `TESTFLAG-NN` values for smoke tests, never real `CTF{...}` flags, or you
will burn a flag on a throwaway container.