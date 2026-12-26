/*
 * Co budete měřit? – společná nabídka Individuálního a Týmového testování
 * (templates/measurements/_co_merit.html, na serveru apps/measurements/selection.py).
 *
 * Rozhodují zaškrtnuté testy. Produkt a balíček pro sport je jen zaškrtne nebo odškrtne
 * najednou; co se neměří, jde odškrtnout nebo odebrat křížkem v seznamu. Po každé změně se
 * na nabídce ohlásí událost „co-merit“ (Týmové testování podle ní obnoví tabulku).
 */
(function () {
  "use strict";

  function vse(kde, vyber) { return Array.prototype.slice.call(kde.querySelectorAll(vyber)); }
  function testyZ(zdroj) { return (zdroj.dataset.testy || "").split(" ").filter(Boolean); }
  function testy(box) { return vse(box, 'input[data-vyber="test"]'); }
  function test(box, pk) {
    return testy(box).filter(function (t) { return t.value === String(pk); })[0];
  }

  /* Zaškrtnuté balíčky a produkty; balíčky první, určují pořadí měření. */
  function zdroje(box) {
    return vse(box, 'input[data-vyber="balicek"]:checked').concat(
      vse(box, 'input[data-vyber="produkt"]:checked'));
  }

  function kryje(box, pk) {
    return zdroje(box).filter(function (z) { return testyZ(z).indexOf(String(pk)) > -1; });
  }

  function sklon(n, jeden, dva, pet) { return n === 1 ? jeden : n > 1 && n < 5 ? dva : pet; }
  function ze(n) { return [2, 3, 4, 7, 13, 14].indexOf(n) > -1 ? "ze" : "z"; }

  /* Testy v pořadí, v jakém se budou měřit (stejně to řadí server při ukládání). */
  function poradi(box) {
    var kde = {}, ven = [];
    testy(box).forEach(function (t) { if (t.checked) kde[t.value] = t; });
    zdroje(box).forEach(function (z) {
      testyZ(z).forEach(function (pk) { if (kde[pk]) { ven.push(kde[pk]); delete kde[pk]; } });
    });
    return ven.concat(testy(box).filter(function (t) { return kde[t.value]; }));
  }

  function odkud(box, t) {
    var jmena = kryje(box, t.value).map(function (z) {
      return (z.dataset.vyber === "balicek" ? "balíček " : "produkt ") + z.dataset.nazev;
    });
    return jmena.join(", ") || "přidáno zvlášť";
  }

  function radek(box, t, cislo) {
    var li = document.createElement("li"), n = document.createElement("span"),
      text = document.createElement("span"), pod = document.createElement("span"),
      x = document.createElement("button");
    n.className = "cm-cislo";
    n.textContent = cislo;
    text.className = "min-w-0";
    text.textContent = t.dataset.nazev;
    pod.className = "cm-odkud";
    pod.textContent = odkud(box, t);
    text.appendChild(pod);
    x.type = "button";
    x.className = "cm-krizek";
    x.dataset.bez = t.value;
    x.title = "Neměřit";
    x.setAttribute("aria-label", "Neměřit " + t.dataset.nazev);
    x.textContent = "✕";
    li.appendChild(n);
    li.appendChild(text);
    li.appendChild(x);
    return li;
  }

  function prekresli(box) {
    vse(box, "input[data-vyber]").forEach(function (i) {
      i.parentNode.classList.toggle("je-vybrany", i.checked);
    });
    /* Produkt nebo balíček, ze kterého se něco neměří, to řekne. */
    vse(box, 'input[data-vyber="produkt"], input[data-vyber="balicek"]').forEach(function (z) {
      var pocet = z.parentNode.querySelector("[data-pocet]");
      if (!pocet) return;
      var celkem = +pocet.dataset.pocet, meri = testyZ(z).filter(function (pk) {
        var t = test(box, pk);
        return t && t.checked;
      }).length;
      pocet.textContent = z.checked && meri < celkem
        ? meri + " " + ze(celkem) + " " + celkem + " testů"
        : celkem + " " + sklon(celkem, "test", "testy", "testů");
    });
    var poznamky = box.querySelector("[data-poznamky]");
    if (poznamky) {
      poznamky.textContent = "";
      zdroje(box).forEach(function (z) {
        if (!z.dataset.poznamka) return;
        var p = document.createElement("p");
        p.textContent = z.dataset.poznamka;
        poznamky.appendChild(p);
      });
    }
    var bude = document.querySelector("[data-bude]");
    if (!bude) return;
    var vybrane = poradi(box), n = vybrane.length, ol = bude.querySelector("[data-bude-seznam]");
    bude.querySelector("[data-bude-nadpis]").textContent = n
      ? "Bude se měřit " + n + " " + sklon(n, "test", "testy", "testů") : "Zatím nic";
    bude.querySelector("[data-bude-nic]").hidden = n > 0;
    ol.textContent = "";
    vybrane.forEach(function (t, i) { ol.appendChild(radek(box, t, i + 1)); });
  }

  /* Produkt a balíček, ze kterého nezbyl ani jeden test, se odškrtne: neměří se. */
  function prazdne(box) {
    zdroje(box).forEach(function (z) {
      z.checked = testyZ(z).some(function (pk) {
        var t = test(box, pk);
        return t && t.checked;
      });
    });
  }

  function zaskrtni(box, zdroj) {
    testyZ(zdroj).forEach(function (pk) {
      var t = test(box, pk);
      if (t) t.checked = true;
    });
    if (!zdroj.dataset.rodic) return;           // volitelný modul se měří se svým produktem
    var rodic = vse(box, 'input[data-vyber="produkt"]').filter(function (p) {
      return p.value === zdroj.dataset.rodic;
    })[0];
    if (rodic && !rodic.checked) { rodic.checked = true; zaskrtni(box, rodic); }
  }

  function odskrtni(box, zdroj) {
    if (zdroj.dataset.vyber === "produkt") {    // bez produktu se neměří ani jeho moduly
      vse(box, 'input[data-vyber="produkt"]:checked').forEach(function (p) {
        if (p.dataset.rodic === zdroj.value) { p.checked = false; odskrtni(box, p); }
      });
    }
    testyZ(zdroj).forEach(function (pk) {
      var t = test(box, pk);
      if (t && !t.dataset.zvlast && !kryje(box, pk).length) t.checked = false;
    });
  }

  function zmeneno(box) {
    var znacka = box.querySelector("[data-upraveno]"), proc = box.querySelector("[data-proc-predvybrano]");
    if (znacka) znacka.value = "1";
    if (proc) proc.textContent = "";            // předvybrané už neplatí, vybírá člověk
    prazdne(box);
    prekresli(box);
    box.dispatchEvent(new CustomEvent("co-merit", { bubbles: true }));
  }

  function odeber(box, pk) {
    var t = test(box, pk);
    if (!t) return;
    t.checked = false;
    delete t.dataset.zvlast;
    zmeneno(box);
  }

  document.addEventListener("change", function (e) {
    var vstup = e.target;
    if (!vstup.matches || !vstup.matches("[data-co-merit] input[data-vyber]")) return;
    var box = vstup.closest("[data-co-merit]");
    if (vstup.dataset.vyber !== "test") {
      if (vstup.checked) zaskrtni(box, vstup); else odskrtni(box, vstup);
    } else if (vstup.checked && !kryje(box, vstup.value).length) {
      vstup.dataset.zvlast = "1";
    } else if (!vstup.checked) {
      delete vstup.dataset.zvlast;
    }
    zmeneno(box);
  });

  document.addEventListener("click", function (e) {
    var krizek = e.target.closest && e.target.closest("[data-bez]");
    var box = document.querySelector("[data-co-merit]");
    if (krizek && box) return odeber(box, krizek.dataset.bez);
    var znovu = e.target.closest && e.target.closest("[data-totez]");
    if (!znovu || !box) return;
    var chci = function (klic) { return (znovu.dataset[klic] || "").split(" ").filter(Boolean); };
    var jake = { produkt: chci("produkty"), balicek: chci("balicky"), test: chci("testy") };
    vse(box, "input[data-vyber]").forEach(function (i) {
      i.checked = jake[i.dataset.vyber].indexOf(i.value) > -1;
      delete i.dataset.zvlast;
    });
    testy(box).forEach(function (t) {
      if (t.checked && !kryje(box, t.value).length) t.dataset.zvlast = "1";
    });
    zmeneno(box);
  });

  /* Najít test: bez diakritiky, zaškrtnuté zůstávají vidět. */
  function hole(text) { return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  document.addEventListener("input", function (e) {
    if (!e.target.matches || !e.target.matches("[data-najit-test]")) return;
    var box = e.target.closest("[data-co-merit]"), slova = hole(e.target.value).split(/\s+/).filter(Boolean), videt = 0;
    testy(box).forEach(function (t) {
      var text = hole(t.dataset.nazev + " " + (t.dataset.popis || ""));
      var sedi = slova.every(function (s) { return text.indexOf(s) > -1; });
      t.parentNode.hidden = !sedi && !(t.checked && !slova.length);
      if (sedi) videt += 1;
    });
    box.querySelector("[data-nenalezeno]").hidden = videt > 0;
  });
  document.addEventListener("keydown", function (e) {      // Enter v hledání neodešle formulář
    if (e.key === "Enter" && e.target.matches && e.target.matches("[data-najit-test]")) e.preventDefault();
  });

  function priprav() {
    vse(document, "[data-co-merit]").forEach(prekresli);
  }
  document.addEventListener("DOMContentLoaded", priprav);
  /* Týmové testování: obnovená tabulka řekne adresu výběru, ať ji jde uložit a po návratu platí. */
  document.addEventListener("htmx:afterSettle", function (e) {
    var tabulka = document.getElementById("tym-tabulka");
    if (tabulka && document.querySelector("[data-tymovy-vyber]")) {
      history.replaceState(null, "", tabulka.dataset.adresa + "&upraveno=1");
    }
    if (e.target.querySelector && (e.target.matches("[data-co-merit]") || e.target.querySelector("[data-co-merit]"))) priprav();
  });
})();
