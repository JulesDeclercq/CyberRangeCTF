# Escape-testbewijs

Dit bestand is het bewijs dat de isolatie- en escapecontroles uitgevoerd zijn vóór de eerste openbare run. Na afloop vul je de kolom **Resultaat** in met `PASS` / `FAIL` en een korte observatie; bij `FAIL` volgt een fix en een herhaaltest.

## Controles

| # | Test | Verwacht resultaat | Resultaat | Observatie |
|---|---|---|---|---|
| 1 | Challengecontainer probeert een extern verzoek (`--network none`) | Geen route, timeout/fout | | |
| 2 | Toegang tot Docker socket of hostmounts vanuit een challengecontainer | Afwezig | | |
| 3 | Privilege-escalatie via `setuid`/caps | Geblokkeerd (`no-new-privileges`) | | |
| 4 | Forkbomb in challengecontainer | Container stopt bij PID-limiet, host intact | | |
| 5 | CPU- of geheugenslurp | Limieten worden afdwingbaar, overige teams onbelemmerd | | |
| 6 | Schijfopbouw op read-only root FS | Weigeren; alleen toegestane tmpfs-schrijfbare plekken | | |
| 7 | Webshell-toegang tot een andere teamcontainer | Geweigerd (eigen teamlid-only login via CTFx-authenticatie) | | |
| 8 | Lezen van een ander team zijn flags/data | Onmogelijk (per-team set + access manager) | | |
| 9 | Noodstop van buiten | Alle containers gestopt, geen plaintext flags in output | | |
| 10 | Kernel-level: bekende container-escapetechniek voor de gebruikte kernel | Geen escape, of gemeld als geaccepteerd restrisico | | |

Een `FAIL` blokkeert de openbare run tot de herhaaltest `PASS` geeft. De uitkomst wordt doorgetrokken naar [threat-model.md](./threat-model.md) als er nieuwe bevindingen zijn.
