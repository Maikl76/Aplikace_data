// Skladba zprávy: posun bloků šipkami (pořadí na stránce = pořadí ve zprávě),
// důvod skrytí jen u vypnuté povinné části a upozornění na neuložené změny.
document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector("[data-skladba]");
  if (!form) return;

  const sync = (row) => {
    const box = row.querySelector('input[type="checkbox"][name$="-zap"]');
    const reason = row.querySelector("[data-duvod]");
    if (box && reason) reason.hidden = box.checked;
    if (box) row.classList.toggle("skladba-vypnuto", !box.checked);
  };

  form.querySelectorAll("[data-radek]").forEach((row) => {
    sync(row);
    row.addEventListener("change", () => {
      sync(row);
      form.dataset.zmeneno = "1";
    });
  });

  form.addEventListener("click", (event) => {
    const move = event.target.closest("[data-posun]");
    if (move) {
      const row = move.closest("[data-radek]");
      const up = move.dataset.posun === "-1";
      const other = up ? row.previousElementSibling : row.nextElementSibling;
      if (!other || other.hasAttribute("data-pevny")) return;
      if (up) other.before(row); else other.after(row);
      form.dataset.zmeneno = "1";
      move.focus();
      return;
    }
    const confirmed = event.target.closest("[data-potvrdit]");
    if (confirmed && !window.confirm(confirmed.dataset.potvrdit)) event.preventDefault();
  });

  form.addEventListener("submit", () => { form.dataset.odesila = "1"; });
  window.addEventListener("beforeunload", (event) => {
    if (form.dataset.zmeneno && !form.dataset.odesila) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
});
