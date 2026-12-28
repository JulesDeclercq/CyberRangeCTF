// CTFx — copy-to-clipboard button (no framework).
//
// Usage in a template:
//   <code class="invite-code" id="invite-code">K7QM-4XPD</code>
//   <button data-copy-target="invite-code">Copy</button>
//
// The button copies the text of the element with the given id and
// briefly shows "Copied!" as feedback. Falls back to a temporary
// textarea for browsers without the async clipboard API (plain HTTP).

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-target]");
  if (!button) return;

  const source = document.getElementById(button.dataset.copyTarget);
  if (!source) return;

  const text = source.textContent.trim();
  const original = button.textContent;

  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      // Fallback for insecure origins (http://localhost is fine, plain
      // http hosts are not): a hidden textarea + execCommand.
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    button.textContent = "Copied!";
    button.classList.add("copied");
  } catch (err) {
    button.textContent = "Copy failed";
    button.classList.add("copy-failed");
  }

  setTimeout(() => {
    button.textContent = original;
    button.classList.remove("copied", "copy-failed");
  }, 1500);
});