/*
  Import: nahrání souboru hned po přetažení a kontrola se třemi otázkami.
  Prohlížeč jen předvádí, co se uloží; o všem rozhoduje server po odeslání.
*/

function nahraniSouboru() {
  return {
    tahne: false, nacita: false, nazvy: "",
    pustit: function (e) {
      this.tahne = false;
      if (!e.dataTransfer.files.length || this.nacita) return;
      this.$refs.soubor.files = e.dataTransfer.files;
      this.odeslat();
    },
    odeslat: function () {
      var soubory = Array.prototype.slice.call(this.$refs.soubor.files);
      if (!soubory.length || this.nacita) return;
      this.nazvy = soubory.length > 2 ? soubory.length + " souborů" :
        soubory.map(function (f) { return f.name; }).join(" a ");
      this.nacita = true;
      this.$refs.soubor.form.submit();
    }
  };
}

// Zpět v prohlížeči vrací stránku i s „Načítám…“ – ať jde nahrát znovu.
window.addEventListener("pageshow", function (e) {
  if (e.persisted) window.location.reload();
});

/*
  Kontrola souboru: vedle otázek se hned ukazuje, komu se co uloží. ``osoby`` = odpovědi
  {klíč: číslo klienta, novy, preskocit, jiny}, ``jmena`` = {číslo klienta: jméno}.
*/
function kontrolaSouboru() {
  var data = JSON.parse(document.getElementById("kontrola-data").textContent);
  return {
    osoby: data.osoby, jmena: data.jmena, hledani: {}, dny: data.dny, uklada: false,
    komu: function (klic) {
      var volba = this.osoby[klic];
      if (volba === "novy") return data.hinty[klic];
      if (volba === "jiny") return this.jmena[this.hledani[klic]] || "vyberte klienta";
      return this.jmena[volba] || data.hinty[klic];
    },
    stav: function (klic) {
      var volba = this.osoby[klic];
      if (volba === "novy") return "nový klient";
      if (volba === "preskocit") return "vynechá se";
      if (!volba || (volba === "jiny" && !this.hledani[klic])) return "čeká na odpověď";
      return "";
    },
    pocet: function () {
      var osoby = this.osoby;
      return Object.keys(osoby).filter(function (k) { return osoby[k] !== "preskocit"; }).length;
    },
    novych: function () {
      var osoby = this.osoby;
      return Object.keys(osoby).filter(function (k) { return osoby[k] === "novy"; }).length;
    },
    vsem: function (klice, volba) {
      var osoby = this.osoby;
      klice.forEach(function (k) { osoby[k] = volba; });
    }
  };
}

function klientu(n) { return n + (n === 1 ? " klient" : n > 1 && n < 5 ? " klienti" : " klientů"); }

/*
  Vysvětlení neznámého souboru: co je ve sloupcích a jak aplikace přečte první řádek.
*/
function vysvetleniSouboru() {
  var data = JSON.parse(document.getElementById("vysvetleni-data").textContent);
  var ukazatele = {};
  data.ukazatele.forEach(function (m) { ukazatele[m.id] = m; });
  return {
    test: data.test, sloupce: data.sloupce, vsechny: false,
    // Jiný test má jiné ukazatele: návrhy se přepočítají, co už někdo vybral ručně, zůstane.
    navrhnout: function () {
      var self = this;
      fetch("?navrhy=" + encodeURIComponent(this.test), { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (odpoved) {
          if (!odpoved) return;
          self.sloupce.forEach(function (s) {
            var navrh = odpoved.sloupce[s.i];
            if (s.rucne || !navrh) return;
            s.what = navrh.what || ""; s.side = navrh.side || "";
            s.segment = navrh.segment || ""; s.factor = navrh.factor || "1";
          });
        }).catch(function () {});
    },
    vlastni: function () { return data.vlastni[this.test] || []; },
    ukazateleTestu: function () {
      var moje = this.vlastni();
      return data.ukazatele.filter(function (m) { return moje.indexOf(m.id) >= 0; });
    },
    ostatni: function () {
      var moje = this.vlastni();
      return data.ukazatele.filter(function (m) { return moje.indexOf(m.id) < 0; });
    },
    jeHodnota: function (s) { return s.what === "nova" || /^\d+$/.test(s.what); },
    // Ručně vybraný ukazatel: převod podle jednotek (sloupec v g, ukazatel v kg → × 0,001).
    vybrano: function (s) {
      s.rucne = true;
      var m = ukazatele[s.what];
      s.factor = (m && data.prevody[s.unit + ">" + m.unit.toLowerCase()]) || "1";
    },
    jineJednotky: function (s) {
      var m = ukazatele[s.what];
      if (!m || !m.unit || !s.unit || s.unit === m.unit.toLowerCase()) return "";
      if (s.factor && s.factor !== "1") return "";
      return "Sloupec je v " + s.unit + ", ukazatel v " + m.unit + ". Nepatří sem jiný ukazatel?";
    },
    prvni: function (co) {
      var s = this.sloupce.find(function (x) { return x.what === co; });
      return s && s.samples.length ? s.samples[0] : "";
    },
    kdo: function () {
      var jmeno = this.prvni("name_column") ||
        [this.prvni("first_name_column"), this.prvni("last_name_column")].filter(Boolean).join(" ");
      var cislo = this.prvni("id_column");
      return jmeno || (cislo ? "klient číslo " + cislo : "");
    },
    hodnoty: function () {
      var self = this;
      return this.sloupce.filter(function (s) { return self.jeHodnota(s) && s.samples.length; }).map(function (s) {
        var m = ukazatele[s.what];
        var cislo = parseFloat(String(s.samples[0]).replace(/\s/g, "").replace(",", "."));
        var nasobek = parseFloat(String(s.factor || "1").replace(",", ".")) || 1;
        var strana = s.side === "L" ? ", levá" : s.side === "R" ? ", pravá" : "";
        return { nazev: (m ? m.short : s.new_name) + (s.segment ? ", " + s.segment : "") + strana,
          hodnota: isNaN(cislo) ? s.samples[0] : String(Math.round(cislo * nasobek * 1000) / 1000).replace(".", ","),
          jednotka: m ? m.unit : s.new_unit };
      });
    }
  };
}
