// Co účet nesmí uložit, to mu stránka nenabízí: tlačítka zmizí a vyplněné údaje jdou jen číst.
// Pravidla dává server (apps/core/middleware.py: write_rules) – tady se nic nerozhoduje, server
// nepovolené uložení odmítne tak jako tak.
(function () {
  var data = document.getElementById("pravidla-zapisu");
  if (!data) return;
  var pravidla = JSON.parse(data.textContent).map(function (p) { return [new RegExp(p[0]), p[1]]; });

  function duvod(adresa) {
    var cesta = new URL(adresa || location.href, location.href).pathname;
    var p = pravidla.filter(function (p) { return p[0].test(cesta); })[0];
    return p ? p[1] : "";
  }

  function schovej(e) { e.disabled = true; e.style.display = "none"; }

  var receno = {};
  function rekni(f, proc) {                  // proč to nejde, jednou na stránce
    if (receno[proc] && document.contains(receno[proc])) return;
    var p = receno[proc] = document.createElement("p");
    p.className = "text-sm text-muted mb-2";
    p.textContent = proc;
    f.parentNode.insertBefore(p, f);
  }

  function projdi() {
    document.querySelectorAll("form").forEach(function (f) {
      var hx = f.getAttribute("hx-post");
      if (!hx && (f.getAttribute("method") || "").toLowerCase() !== "post") return;
      var cil = hx || f.getAttribute("action"), proc = duvod(cil), zbyva = false;
      Array.prototype.forEach.call(f.elements, function (e) {
        if (e.type !== "submit") return;
        if (duvod(e.getAttribute("formaction") || cil)) schovej(e); else zbyva = true;
      });
      if (!proc || zbyva) return;
      var vyplneno = false;
      Array.prototype.forEach.call(f.elements, function (e) {
        if (e.type === "hidden" || e.type === "submit") return;
        vyplneno = vyplneno || (/checkbox|radio/.test(e.type) ? e.checked : !!(e.value || "").trim());
        e.disabled = true;
      });
      if (vyplneno) rekni(f, proc); else f.style.display = "none";
    });
    document.querySelectorAll("button[hx-post]").forEach(function (b) {
      if (duvod(b.getAttribute("hx-post"))) schovej(b);
    });
  }

  document.addEventListener("DOMContentLoaded", projdi);
  document.addEventListener("htmx:afterSettle", projdi);
})();
