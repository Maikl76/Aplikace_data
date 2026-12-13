// Vnější vchod (z internetu): odkazy, které vedou jen do laboratoře, na stránce zešednou
// a řeknou proč. Seznam adres dává server (apps/core/entrance.py) – tady se nic nerozhoduje,
// jen se ukazuje; server takovou adresu odmítne tak jako tak.
(function () {
  var data = document.getElementById("vnejsi-pravidla");
  if (!data) return;
  var rules = JSON.parse(data.textContent);
  var allowed = rules.povolene.map(function (p) { return new RegExp(p); });
  var lab = rules.laborator.map(function (p) { return new RegExp(p); });

  function open(path) {
    return allowed.some(function (r) { return r.test(path); }) &&
      !lab.some(function (r) { return r.test(path); });
  }

  function mark(root) {
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll("a[href]").forEach(function (a) {
      var url;
      try { url = new URL(a.getAttribute("href"), location.href); } catch (e) { return; }
      if (url.origin !== location.origin || open(url.pathname)) return;
      a.classList.add("jen-v-laboratori");
      a.setAttribute("title", "Jen z počítačů v laboratoři");
    });
  }

  document.addEventListener("DOMContentLoaded", function () { mark(document); });
  document.addEventListener("htmx:afterSwap", function (e) { mark(e.target); });
})();
