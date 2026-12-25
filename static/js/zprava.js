/*
 * Stránka zprávy (Zprávy → K vydání): vedle formuláře je zpráva, jak ji čtenář dostane.
 * Náhled vykreslí server; co se právě píše a zaškrtává, se do něj promítne hned tady – ukládá
 * se až tlačítkem. Texty se vkládají jako text, nikdy jako HTML.
 */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector("[data-zprava]");
    var nahled = document.querySelector("[data-nahled]");
    if (!form || !nahled) return;
    var ramec = nahled.querySelector("[data-ramec]");
    var tisk = nahled.querySelector("[data-tisk]");
    var hlavni = form.querySelector("[data-hlavni-pole]");
    var vlastni = form.querySelector("[data-vlastni-pole]");
    var puvodni = {};               // položky seznamu ze serveru i s důvodem, podle textu

    function radky(text) {
      return (text || "").split("\n").map(function (r) {
        return r.trim().replace(/^[•\-–* ]+/, "").trim();
      }).filter(Boolean);
    }

    function vybrana() {
      return Array.prototype.map.call(
        form.querySelectorAll('input[name="rada"]:checked'), function (i) { return i.dataset.text; });
    }

    /* Odstavce jako v aplikaci: krátká zpráva po řádcích, jinak prázdný řádek = nový odstavec. */
    function odstavce(dok, cil, text) {
      var delit = cil.dataset.textHlavni === "radky" ? /\n+/ : /\n{2,}/;
      cil.textContent = "";
      (text || "").replace(/\r/g, "").split(delit).forEach(function (cast) {
        if (!cast.trim()) return;
        var p = dok.createElement("p");
        cast.split("\n").forEach(function (r, i) {
          if (i) p.appendChild(dok.createElement("br"));
          p.appendChild(dok.createTextNode(r));
        });
        cil.appendChild(p);
      });
    }

    function seznam(dok, ul, texty) {
      ul.textContent = "";
      texty.forEach(function (t) {
        var li = puvodni[t] ? dok.importNode(puvodni[t], true) : dok.createElement("li");
        if (!puvodni[t]) li.textContent = t;
        ul.appendChild(li);
      });
    }

    /* Krátká zpráva: část Co s tím; když v ní zatím nic nebylo, vznikne za částí To hlavní. */
    function kratka(dok, texty) {
      var cast = dok.querySelector("[data-rady]");
      if (!cast) {
        var pred = dok.querySelector("[data-hlavni]");
        if (!pred || !texty.length) return;
        cast = dok.createElement("section");
        cast.className = pred.classList.contains("zz-blok") ? "zz-blok zz-co-s-tim" : "kr-rady";
        cast.setAttribute("data-rady", "");
        var h = dok.createElement("h2");
        h.textContent = "Co s tím";
        cast.appendChild(h);
        pred.parentNode.insertBefore(cast, pred.nextSibling);
      }
      var ul = cast.querySelector("[data-seznam-rad]");
      if (!ul) {
        ul = dok.createElement("ul");
        ul.setAttribute("data-seznam-rad", "");
        cast.insertBefore(ul, cast.querySelector("h2").nextSibling);
      }
      seznam(dok, ul, texty);
      cast.style.display = texty.length || cast.querySelector("p") ? "" : "none";
    }

    /* Podrobná zpráva: doporučení a komentář zvlášť. */
    function podrobna(dok, cast, texty, komentar) {
      cast.textContent = "";
      if (texty.length) {
        var ul = dok.createElement("ul");
        ul.className = "doporuceni";
        seznam(dok, ul, texty);
        cast.appendChild(ul);
      }
      if (komentar.trim()) {
        var p = dok.createElement("p"), b = dok.createElement("strong"), d = dok.createElement("div");
        b.textContent = "Komentář diagnostika";
        p.appendChild(b);
        cast.appendChild(p);
        odstavce(dok, d, komentar);
        cast.appendChild(d);
      }
    }

    function obnov() {
      if (!ramec) return;           // zprávu se jménem smí otevřít jen ten, kdo jména vidí
      var dok;
      try { dok = ramec.contentDocument; } catch (e) { return; }
      if (!dok || !dok.body) return;
      var text = dok.querySelector("[data-text-hlavni]");
      if (text && hlavni) odstavce(dok, text, hlavni.value);
      if (!form.querySelector('input[name="komu"]')) {      // genetická zpráva: jen slovo z laboratoře
        var slovo = dok.querySelector("[data-slovo]"), obal = dok.querySelector("[data-slovo-cast]");
        if (slovo && vlastni) odstavce(dok, slovo, vlastni.value);
        if (obal && vlastni) obal.style.display = vlastni.value.trim() ? "" : "none";
        return;
      }
      var cast = dok.querySelector("[data-rady-podrobne]");
      if (cast) podrobna(dok, cast, vybrana(), vlastni ? vlastni.value : "");
      else kratka(dok, vybrana().concat(radky(vlastni && vlastni.value)));
    }

    if (ramec) ramec.addEventListener("load", function () {
      puvodni = {};
      try {
        ramec.contentDocument.querySelectorAll("[data-seznam-rad] li").forEach(function (li) {
          var prvni = li.firstChild;
          if (prvni) puvodni[prvni.textContent.trim()] = li.cloneNode(true);
        });
      } catch (e) { return; }
      obnov();
    });
    form.addEventListener("input", obnov);
    form.addEventListener("change", obnov);

    /* Pole roste s textem, ať je vidět celý. */
    form.querySelectorAll("[data-hlavni-pole], [data-vlastni-pole]").forEach(function (pole) {
      var vyska = function () {
        pole.style.height = "auto";
        pole.style.height = pole.scrollHeight + 2 + "px";
      };
      pole.addEventListener("input", vyska);
      vyska();
    });

    /* Čtenář a podrobná podoba: jiná podoba téhož konceptu, vykreslí ji server. */
    var kdoTed = nahled.querySelector("[data-ctenar].je-ted");
    var dlouha = form.querySelector('input[name="podrobna"]');
    kdoTed = kdoTed ? kdoTed.dataset.ctenar : "";
    function nacti() {
      var volby = "&pro=" + kdoTed + (dlouha ? "&podrobna=" + (dlouha.checked ? "1" : "0") : "");
      if (ramec) ramec.src = nahled.dataset.adresa + "?ramec=1" + volby + (kdoTed === "lekar" ? "" : "&zive=1");
      tisk.href = nahled.dataset.adresa + "?okno=1" + volby;
    }
    if (dlouha) dlouha.addEventListener("change", nacti);
    nahled.querySelectorAll("[data-ctenar]").forEach(function (tlacitko) {
      tlacitko.addEventListener("click", function () {
        kdoTed = tlacitko.dataset.ctenar;
        nahled.querySelectorAll("[data-ctenar]").forEach(function (t) {
          var ted = t === tlacitko;
          t.classList.toggle("je-ted", ted);
          t.setAttribute("aria-pressed", ted ? "true" : "false");
        });
        nacti();
      });
    });

    /* Text od modelu, který se právě píše: vloží se, jen když do pole mezitím nikdo nepsal. */
    var pise = form.querySelector("[data-pise]");
    if (pise && hlavni) {
      var pred = hlavni.value;
      var ptej = function () {
        fetch(pise.dataset.pise, { headers: { Accept: "application/json" } })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (d.pise) { setTimeout(ptej, 4000); return; }
            if (hlavni.value === pred) {
              hlavni.value = hlavni.defaultValue = d.text;
              hlavni.dispatchEvent(new Event("input"));
              pise.textContent = d.text === pred ? "Jazykový model text nezměnil."
                : "Text napsal jazykový model. Přečtěte ho a opravte, co nesedí.";
              obnov();
            } else {
              pise.textContent = "Jazykový model dopsal, váš text zůstal. Jeho znění je v historii zprávy.";
            }
          }).catch(function () { setTimeout(ptej, 8000); });
      };
      setTimeout(ptej, 2500);
    }

    /* Odchod ze stránky s rozepsaným textem: prohlížeč se zeptá. */
    var odesila = false;
    form.addEventListener("submit", function () { odesila = true; });
    window.addEventListener("beforeunload", function (e) {
      if (odesila) return;
      var zmena = Array.prototype.some.call(form.querySelectorAll("textarea"), function (t) {
        return t.value !== t.defaultValue;
      }) || Array.prototype.some.call(form.querySelectorAll('input[type="checkbox"]'), function (i) {
        return i.checked !== i.defaultChecked;
      });
      if (zmena) { e.preventDefault(); e.returnValue = ""; }
    });

    var dotaz = document.getElementById("dotaz");
    if (dotaz) { dotaz.scrollIntoView({ block: "center" }); dotaz.focus({ preventScroll: true }); }
  });
})();
