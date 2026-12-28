# Webshell "stuck at connecting…" — Root Cause & Fix

**Status: RESOLVED and verified end-to-end.** The player web terminal hung on
"connecting…" forever and the browser never even sent a WebSocket request.
The user's hunch — *could this be the copy-paste code we added?* — was exactly
right.

## The real root cause: a JavaScript crash before the socket was created

The web terminal is a single inline `<script>` in `terminal.html`. It creates the
xterm terminal, loads a few add-ons, and only **then** opens the WebSocket with
`new WebSocket(...)` near the bottom of the script. If anything in the script
throws before that line, the socket is never created and the status label — which
starts as the literal HTML text "connecting…" — is never updated. Result: an
eternal "connecting…" with no error and no network traffic.

The clipboard feature added the copy/paste add-ons and instantiated them like this:

```js
if (window.ClipboardAddon) { term.loadAddon(new ClipboardAddon()); }
if (window.WebLinksAddon)   { term.loadAddon(new WebLinksAddon()); }
```

That guard passed, but the constructor call threw:

```
TypeError: ClipboardAddon is not a constructor
```

### Why the constructor call threw

The vendored add-on files are webpack **UMD** bundles. Their browser global is a
*namespace object*, not the class itself:

- `window.ClipboardAddon` = `{ ClipboardAddon: class, BrowserClipboardProvider: class, Base64: class }`
- `window.WebLinksAddon`  = `{ WebLinksAddon: class }`

So `window.ClipboardAddon` is truthy (the `if` guard is happy), but
`new ClipboardAddon()` is really `new {ClipboardAddon: class}()` — constructing a
plain object, which throws. The first throw killed the whole script, so the
WebSocket line below it never ran. (`window.WebLinksAddon` had the identical
shape problem and would have thrown next.)

For contrast, the **Fit** add-on was already used correctly as
`new FitAddon.FitAddon()` — it unwraps the namespace, which is why only the two
newly-added add-ons broke things.

### How we proved it

A small mock-browser harness ran the *real* inline script against the *real*
vendored add-on files with `Terminal`/`WebSocket` stubbed. Before the fix it
reproduced the exact symptom:

```
INLINE SCRIPT THREW: ClipboardAddon is not a constructor   → no WebSocket created
```

This also matched the nginx logs: the player fetched the page and all static
assets (HTTP 200) but **no `/ws/terminal/...` request ever arrived** — the browser
never tried, because the JS died first.

## The fix

In `ctfx/templates/terminal.html`, unwrap the namespace object before
constructing, and make add-on loading non-fatal so a broken add-on can *never*
again take the terminal connection down with it:

```js
function addonClass(ns, name) {
  if (typeof ns === "function") { return ns; }
  return (ns && typeof ns[name] === "function") ? ns[name] : null;
}
try {
  var ClipClass = addonClass(window.ClipboardAddon, "ClipboardAddon");
  if (ClipClass) { term.loadAddon(new ClipClass()); }
  var LinkClass = addonClass(window.WebLinksAddon, "WebLinksAddon");
  if (LinkClass) { term.loadAddon(new LinkClass()); }
} catch (addonErr) {
  console.warn("optional xterm addon failed to load:", addonErr);
}
```

Two layers of safety:
1. **Correct construction** — works whether the global is a class or a namespace object.
2. **Non-fatal add-ons** — even if an add-on is missing or broken, the worst case
   is no OSC-52 clipboard / clickable links. The terminal and WebSocket still come up.

## Verification

1. **Mock harness** re-run against the fixed script:
   `WebSocket CREATED: wss://cyberrange.ctf/ws/terminal/12` — no throw.
2. **Deployed page** (fetched as `player-jules`): the `addonClass` helper is present
   and the `new WebSocket(...)` line is intact.
3. **End-to-end live test**: logged in as `player-jules`, opened a real WebSocket to
   `/ws/terminal/12` with the session cookie. Result:
   - Handshake: **HTTP 101 (upgraded)**
   - First frame: `{"type":"ready","container":"cyberrange-web-01-team01","user":"player-jules"}`
   - Followed by real shell output (the challenge workspace banner).

The player now connects and lands directly in the challenge workspace.

## Notes / side findings

- The stopped **instance 12** was a *separate*, real issue that also had to be fixed
  (relaunched `WEB-01`/team01). But even with it running, the JS crash alone would
  have kept every terminal at "connecting…". Both had to be true for a player to get
  in. The add-on crash is the bug that broke *everyone*, regardless of instance state.
- A cosmetic `bash: no job control in this shell` warning appears in the PTY output.
  It is harmless (no controlling TTY for job control) and unrelated to this fix.

## Prevention

- When adding any browser script before the WebSocket line, wrap optional pieces in
  `try/catch` so they can't silently kill the connection path.
- For UMD add-ons, prefer the namespace-unwrap pattern (`new NS.Class()`) that the
  Fit add-on already used, and keep a mock-harness check in the loop when the inline
  script changes.

## Files

- Source template: `CyberRangeCTF/ctfx/templates/terminal.html`
- Deployed on VM: `/home/docker-runner/ctfx/ctfx/templates/terminal.html` (same fix,
  owner `docker-runner`, mode `644`; Jinja auto-reloads, no service restart needed).