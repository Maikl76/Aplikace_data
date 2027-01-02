/*
 * Stránka zprávy (Zprávy → K vydání, i týmová zpráva). Vlevo tři otázky, vpravo zpráva, jak
 * ji čtenář dostane. Co se napíše a zaškrtne, je ve zprávě hned vidět a uloží se samo; na
 * cokoliv ve zprávě se dá kliknout a změnit to na místě. Každou změnu vrátí Zpět o krok.
 *
 * Texty se do stránky vkládají jako text, nikdy jako HTML. HTML zprávy, nabídky doporučení
 * a okének posílá jen server. Bez skriptu funguje formulář tlačítky (docs/zpravy.md).
 */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector("[data-zprava]");
    var nahled = document.querySelector("[data-nahled]");
    if (!form || !nahled) return;
    var ramec = nahled.querySelector("[data-ramec]");
    var adresa = form.dataset.uprava || "";          // prázdná = zpráva se tu jen čte
    var hlavni = form.querySelector("[data-hlavni-pole]");
    var vlastni = form.querySelector("[data-vlastni-pole]");
    var ulozeno = nahled.querySelector("[data-ulozeno]");
    var zpet = nahled.querySelector("[data-zpet]");
    var hlaska = nahled.querySelector("[data-hlaska]");
    var kdo = nahled.querySelector("[data-ctenar].je-ted");
    kdo = kdo ? kdo.dataset.ctenar : "";

    function el(kde, vyber) { return kde ? kde.querySelector(vyber) : null; }
    function vse(kde, vyber) { return kde ? Array.prototype.slice.call(kde.querySelectorAll(vyber)) : []; }
    function dokument() {
      try { return ramec && ramec.contentDocument && ramec.contentDocument.body ? ramec.contentDocument : null; } catch (e) { return null; }
    }
    function okno() { return ramec.contentWindow; }
    function klidne() { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; }

    /* --- ukládání ------------------------------------------------------------------------- */
    var fronta = Promise.resolve(), cekaji = {}, casovac = null, verze = 0, neulozeno = false;

    function telo(data) {
      var out = new URLSearchParams();
      Object.keys(data).forEach(function (k) {
        [].concat(data[k]).forEach(function (v) { out.append(k, v); });
      });
      return out;
    }
    /* Uloží jednu úpravu a vrátí stav stránky. Úpravy jdou po jedné, ať se nepředběhnou. */
    function posli(data) {
      var ukol = fronta.then(function () {
        return fetch(adresa, {
          method: "POST", body: data instanceof FormData ? data : telo(data), credentials: "same-origin",
          keepalive: !(data instanceof FormData),
          headers: { "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value, Accept: "application/json" }
        }).then(function (r) {
          return r.json().catch(function () { throw new Error("Nepodařilo se uložit. Obnovte prosím stránku."); });
        }, function () { throw new Error("Nepodařilo se uložit, zkontrolujte připojení."); });
      }).then(function (d) { if (d.chyba) throw new Error(d.chyba); return d; });
      fronta = ukol.catch(function () {});
      return ukol;
    }
    function pis(text, spatne) {
      if (!ulozeno) return;
      ulozeno.textContent = text;
      ulozeno.classList.toggle("je-spatne", !!spatne);
    }
    /* Hláška nad zprávou; ``volby`` = co jde hned udělat, třeba Vrátit. */
    function rekni(text, volby) {
      if (!hlaska) return;
      hlaska.textContent = text || "";
      hlaska.hidden = !text;
      (volby || []).forEach(function (v) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "link";
        b.textContent = v.text;
        b.addEventListener("click", v.co);
        hlaska.appendChild(document.createTextNode(" "));
        hlaska.appendChild(b);
      });
    }

    function pole(jmeno) {
      if (jmeno === "summary") return hlavni.value;
      if (jmeno === "custom_note") return vlastni.value;
      var vstupy = vse(form, 'input[name="' + jmeno + '"]');
      if (jmeno === "podrobna" || jmeno === "show_name") return vstupy.some(function (i) { return i.type === "checkbox" && i.checked; }) ? "1" : "0";
      return vstupy.filter(function (i) { return i.checked; }).map(function (i) { return i.value; });
    }
    function zmeneno(jmeno, hned, hodnota) {
      if (!adresa) return;
      cekaji[jmeno] = (cekaji[jmeno] || []).concat(hodnota ? [hodnota] : []);
      rekni("");
      verze += 1;
      pis("Ukládám…");
      clearTimeout(casovac);
      casovac = setTimeout(uloz, hned ? 120 : 800);
    }
    function uloz() {
      clearTimeout(casovac);
      var jmena = Object.keys(cekaji);
      if (!adresa || !jmena.length) return fronta;
      var data = { akce: "formular", pole: jmena.join(","), pro: kdo }, moje = verze, poslane = cekaji;
      jmena.forEach(function (j) { data[j] = pole(j); data["zmena-" + j] = poslane[j]; });
      cekaji = {};
      return posli(data).then(function (d) {
        neulozeno = false;
        prijmi(d, moje);
        obnovZpravu();
      }, function (chyba) {
        jmena.forEach(function (j) { cekaji[j] = poslane[j].concat(cekaji[j] || []); });
        neulozeno = true;
        pis(chyba.message, true);
        casovac = setTimeout(uloz, 6000);
      });
    }

    /* Stav po uložení do formuláře – jen když se mezitím nic dalšího nenapsalo. */
    var nabidka = null;
    function stejne(a, b) { return (a || "").replace(/\r/g, "").trim() === (b || "").trim(); }
    function dej(prvek, text) {
      if (!prvek || stejne(prvek.value, text)) return;
      prvek.value = prvek.defaultValue = text;
      vyska(prvek);
    }
    function html(cil, text) { if (cil && text !== undefined && cil.dataset.html !== text) { cil.innerHTML = text; cil.dataset.html = text; } }
    function prijmi(d, moje) {
      if (d.pise) cekejNaText();
      if (zpet) zpet.disabled = !d.zpet;
      if (moje !== undefined && moje !== verze) return;                // píše se dál, uloží se znovu
      pis("Uloženo v " + d.ulozeno);
      dej(hlavni, d.summary);
      dej(vlastni, d.custom_note);
      jdeUlozit();
      html(form.querySelector("[data-upozorneni]"), d.upozorneni);
      html(form.querySelector("[data-zmeny]"), d.zmeny);
      html(form.querySelector("[data-navrh-casti]"), d.navrh);
      if (d.navrh_bezi) cekejNaCasti();
      if (d.nabidka !== undefined && d.nabidka !== nabidka) {
        var kde = form.querySelector("[data-nabidka]"), mel = document.activeElement;
        mel = mel && mel.name === "rada" ? mel.value : null;
        if (kde) kde.innerHTML = nabidka = d.nabidka;
        if (mel) vse(kde, 'input[name="rada"]').forEach(function (i) { if (i.value === mel) i.focus({ preventScroll: true }); });
      }
      if (d.komu) vse(form, 'input[name="komu"]').forEach(function (i) { if (!i.disabled) i.checked = d.komu.indexOf(i.value) >= 0; });
      [["podrobna", d.podrobna], ["show_name", d.jmeno]].forEach(function (x) {
        var i = form.querySelector('input[type="checkbox"][name="' + x[0] + '"]');
        if (i && x[1] !== undefined) i.checked = x[1];
      });
    }

    /* --- zpráva vpravo -------------------------------------------------------------------- */
    var kolikata = 0, odlozeno = null, blika = null;

    function adresaNahledu(obnova) {
      return nahled.dataset.adresa + "?ramec=1" + (kdo ? "&pro=" + kdo : "") + (kdo === "lekar" || nahled.dataset.zive === "0" ? "" : "&zive=1") +
        (nahled.dataset.klikat ? "&upravy=1" : "") + (obnova ? "&obnova=1" : "");
    }
    function nacti() {
      if (ramec) ramec.src = adresaNahledu(false);
      var tisk = nahled.querySelector("[data-tisk]");
      if (tisk) tisk.href = nahled.dataset.adresa + "?okno=1" + (kdo ? "&pro=" + kdo : "");
    }
    /* Nová podoba zprávy bez bliknutí: vymění se obsah, posun zůstane. S otevřeným okénkem počká. */
    function obnovZpravu(ukaz) {
      var dok = dokument();
      if (!dok) return Promise.resolve();
      if (okenko || otevira) { odlozeno = ukaz || odlozeno || {}; return Promise.resolve(); }
      var moje = kolikata += 1;
      ramec.setAttribute("aria-busy", "true");
      return fetch(adresaNahledu(true), { credentials: "same-origin" }).then(function (r) { return r.ok && !r.redirected ? r.text() : Promise.reject(); }).then(function (text) {
        if (moje !== kolikata) return;
        if (okenko || otevira) { odlozeno = ukaz || {}; return; }
        var nove = new DOMParser().parseFromString(text, "text/html"), y = okno().pageYOffset;
        dok.body.innerHTML = nove.body.innerHTML;
        priprav(dok);
        dok.dispatchEvent(new Event("rezim"));           // překreslí interaktivní grafy
        okno().scrollTo(0, y);
        if (kRadamPotom || Date.now() - kRadamOd < 900) kRadam(blika && blika.hledej, true);   // posun ještě běžel
        else if (blika) blikni(blika.hledej, true);
        if (ukaz) ukazMisto(ukaz);
      }).catch(function () {}).then(function () { if (moje === kolikata) ramec.removeAttribute("aria-busy"); });
    }
    function priprav(dok) {
      if (nahled.dataset.klikat) vse(dok, "[data-u], [data-klic-prvku]").forEach(function (u) {
        if (!u.hasAttribute("tabindex")) u.setAttribute("tabindex", "0");
      });
    }
    function posun(prvek, konec) {
      if (!prvek) return;
      var w = okno(), r = prvek.getBoundingClientRect(), dno = (konec || prvek).getBoundingClientRect().bottom;
      var o = r.top - 14, navic = dno + 18 - o - w.innerHeight;
      w.scrollTo({ top: Math.max(0, w.pageYOffset + o + Math.max(0, navic)), behavior: klidne() ? "auto" : "smooth" });
    }
    /* Zežloutne místo, které se právě změnilo; po obnovení zprávy barva doběhne tam, kde byla. */
    function blikni(hledej, dobehni) {
      if (!dobehni) blika = { hledej: hledej, od: Date.now() };
      var uz = Date.now() - blika.od;
      if (uz > 2600) { blika = null; return null; }
      var prvek = hledej(dokument());
      if (prvek) { prvek.style.animationDelay = "-" + uz + "ms"; prvek.classList.add("u-blik"); }
      return prvek;
    }
    function podleKlice(druh, klic) {
      return function (dok) {
        var jeho = function (u) { return u.dataset.klic === klic; };
        var u = vse(dok, '[data-u="' + druh + '"]').filter(jeho)[0], x = u ? null : vse(dok, '[data-vyradit="' + druh + '"]').filter(jeho)[0];
        return u || (x && (x.closest("tr, details, [data-kus]") || x.parentNode)) || null;
      };
    }
    function casti(dok) { return dok.querySelector("[data-ziva-zprava]") || dok.body; }
    /* Část zprávy podle id: její nadpis, a když ho nemá, místo před tlačítkem k přidání za ní. */
    function cast(dok, id) {
      var nadpis = podleKlice("cast", id)(dok);
      if (nadpis) return nadpis;
      var za = vse(casti(dok), "[data-pridat]").filter(function (b) { return b.dataset.pridat === id; })[0];
      var pred = za ? za.parentNode.previousElementSibling : null;
      while (pred && pred.classList.contains("u-skryto")) pred = pred.previousElementSibling;
      return pred;
    }
    function ukazMisto(co) {
      var hledej = co.cast ? function (dok) { return cast(dok, co.cast); } : podleKlice(co.druh, co.klic);
      var prvek = blikni(hledej);
      if (!prvek) return;
      var r = prvek.getBoundingClientRect();
      if (r.top < 0 || r.bottom > okno().innerHeight || co.cast) posun(prvek);
      if (co.otevri) otevri(prvek);
    }

    /* --- doporučení: zaškrtnu a hned vidím -------------------------------------------------- */
    function radky(text) {
      return (text || "").split("\n").map(function (r) { return r.trim().replace(/^[•\-–* ]+/, "").trim(); }).filter(Boolean);
    }
    function klicRady(vstup) {
      return vstup.value.indexOf("pravidlo:") === 0 ? { druh: "doporuceni", klic: vstup.value.slice(9) } : { druh: "rada", klic: vstup.value };
    }
    function odstavce(dok, cil, text) {
      var delit = cil.dataset.textHlavni === "radky" ? /\n+/ : /\n{2,}/;
      cil.textContent = "";
      (text || "").replace(/\r/g, "").split(delit).forEach(function (kus) {
        if (!kus.trim()) return;
        var p = dok.createElement("p");
        kus.split("\n").forEach(function (r, i) {
          if (i) p.appendChild(dok.createElement("br"));
          p.appendChild(dok.createTextNode(r));
        });
        cil.appendChild(p);
      });
    }
    /* Než server pošle novou podobu, ukáže se změna hned: stejné položky zůstanou, nové přibudou. */
    function hnedText() {
      var dok = dokument();
      if (!dok || !hlavni || okenko) return;
      vse(dok, "[data-text-hlavni]").forEach(function (cil) { if (!cil.dataset.jen) odstavce(dok, cil, hlavni.value); });
    }
    function hnedRady() {
      var dok = dokument();
      if (!dok || okenko) return;
      if (!form.querySelector("[data-nabidka]")) {           // genetická zpráva: slovo z laboratoře
        var slovo = el(dok, "[data-slovo]"), obal = el(dok, "[data-slovo-cast]");
        if (slovo && vlastni) odstavce(dok, slovo, vlastni.value);
        if (obal && vlastni) obal.style.display = vlastni.value.trim() ? "" : "none";
        return;
      }
      var ul = el(dok, "[data-seznam-rad]");
      if (!ul) return;                                       // část zatím není, přinese ji server
      var jsou = vse(ul, "li"), kratka = !dok.querySelector("[data-rady-podrobne]");
      function radek(druh, klic, text, podoba) {
        var je = jsou.filter(function (li) {
          var u = el(li, "[data-u]");
          return u && (klic ? u.dataset.klic === klic : u.textContent.trim() === text);
        })[0];
        if (je) return je;
        var li = dok.createElement("li"), s = dok.createElement("span");
        s.dataset.u = druh;
        s.dataset.klic = klic || "";
        if (podoba) s.innerHTML = podoba.innerHTML; else s.textContent = text;     // řádky cíle a plánu poslal server
        li.appendChild(s);
        return li;
      }
      var nove = vse(form, 'input[name="rada"]:checked').map(function (i) {
        var k = klicRady(i);
        return radek(k.druh, k.klic, i.dataset.text, i.parentNode.querySelector("[data-podoba]"));
      });
      if (kratka && vlastni) radky(vlastni.value).forEach(function (t) { nove.push(radek("vlastni", "", t)); });
      ul.textContent = "";
      nove.forEach(function (li) { ul.appendChild(li); });
    }
    var kRadamPotom = false, kRadamOd = 0;               // část Co s tím může přinést až server
    function kRadam(hledej, znovu) {
      var dok = dokument();
      if (!dok) return;
      var kde = el(dok, "[data-rady]") || el(dok, "[data-rady-podrobne]"), prvek = hledej ? blikni(hledej, znovu) : null;
      kRadamPotom = !kde;
      if (!znovu) kRadamOd = Date.now();
      posun(kde, prvek);
    }

    form.addEventListener("input", function (e) {
      if (e.target === hlavni) { hnedText(); zmeneno("summary"); } else if (e.target === vlastni) {
        hnedRady(); kRadam(); zmeneno("custom_note");
      }
    });
    form.addEventListener("change", function (e) {
      var i = e.target;
      if (i.name === "rada") {
        var k = klicRady(i);
        hnedRady();
        kRadam(i.checked ? podleKlice(k.druh, k.klic) : null);
        zmeneno("rada", true, i.value);
      } else if (i.name === "komu" || i.name === "show_name") zmeneno(i.name, true, i.value);
      else if (i.name === "podrobna") { zmeneno("podrobna", true); uloz().then(nacti); }
    });

    /* --- okénko na místě, kam se kliklo --------------------------------------------------------- */
    var okenko = null, uNeho = null, otevira = false, POPISY = {
      vypocet: "Tohle číslo aplikace počítá z naměřených hodnot. Když nesedí, klikněte na výsledek, ze kterého vychází.",
      pevne: "Tahle část je ve zprávě vždy a pro všechny stejná.",
      zdroje: "Zdroje sem doplňuje aplikace k tomu, co ve zprávě je. Když nález vyřadíte, zmizí i jeho zdroj.",
      karty: "Texty o genech jsou ze schválených karet. Mění je garant v sekci Genetika.",
      karta: nahled.dataset.karta ? "Jméno, sport a věk bere zpráva z karty klienta, aby byly všude stejné."
        : "Skupinu, trenéra a období bere zpráva z Týmového přehledu. Pro jiné období založte novou zprávu."
    };
    var CELE = { ukazatel: "Vyřadit výsledek", test: "Vyřadit test", klient: "Vyřadit klienta", prvek: "Vyřadit řádek" };

    function znacka(dok, jmeno, trida, text) {
      var p = dok.createElement(jmeno);
      if (trida) p.className = trida;
      if (text) p.textContent = text;
      return p;
    }
    function tlacitko(dok, text, trida, data) {
      var b = znacka(dok, "button", trida, text);
      b.type = data === "uloz" ? "submit" : "button";
      b.setAttribute("data-" + data, "");
      return b;
    }
    function textPrvku(u) {
      var out = "";
      (function projdi(n) {
        n.childNodes.forEach(function (d) {
          if (d.nodeType === 3) out += d.nodeValue.replace(/\s+/g, " ");
          else if (d.nodeName === "BR") out += "\n";
          else if (d.nodeName !== "svg" && d.nodeName !== "SCRIPT" && d.nodeName !== "BUTTON") { projdi(d); if (d.nodeName === "P") out += u.dataset.textHlavni === "radky" ? "\n" : "\n\n"; }
        });
      })(u);
      return out.split("\n").map(function (r) { return r.replace(/ +/g, " ").trim(); }).join("\n").trim();
    }
    function zmeneneOkenko() {
      return !!okenko && vse(okenko, "textarea, input:not([type=hidden]):not([name=jen]), select").some(function (i) {
        if (i.closest("[hidden]")) return false;
        if (i.type === "checkbox") return i.checked !== i.defaultChecked;
        if (i.tagName === "SELECT") return !Array.prototype.some.call(i.options, function (o) { return o.selected && o.defaultSelected; }) && i.selectedIndex > 0;
        return i.value !== (i.dataset.bylo !== undefined ? i.dataset.bylo : i.defaultValue);
      });
    }
    function zavri() {
      if (!okenko) return;
      okenko.remove();
      dokument().body.style.paddingBottom = "";
      if (uNeho) uNeho.classList.remove("je-otevrene");
      okenko = uNeho = null;
      if (!otevira) dozen();
    }
    function chybaOkenka(text, dobre) {
      var p = okenko.querySelector("[data-chyba]") || znacka(dokument(), "p");
      p.className = dobre ? "uo-drobne" : "uo-pozor";
      p.setAttribute("data-chyba", "");
      p.setAttribute("role", dobre ? "status" : "alert");
      p.textContent = text;
      (okenko.querySelector("form:not([hidden])") || okenko).appendChild(p);
      umisti();
    }
    function umisti() {
      var dok = dokument(), w = okno(), kde = uNeho.getBoundingClientRect(), sirka = dok.documentElement.clientWidth;
      var moje = Math.min(480, sirka - 20);
      okenko.style.width = moje + "px";
      okenko.style.left = Math.max(10, Math.min(kde.left, sirka - moje - 10)) + w.pageXOffset + "px";
      okenko.style.top = kde.bottom + w.pageYOffset + 8 + "px";
      var dno = okenko.offsetTop + okenko.offsetHeight + 16, vyska = dok.body.scrollHeight;
      if (dno > vyska) dok.body.style.paddingBottom = dno - vyska + 24 + "px";
      var r = okenko.getBoundingClientRect(), dolu = r.bottom + 12 - w.innerHeight;
      if (dolu > 0) w.scrollBy(0, Math.min(dolu, Math.max(r.top - 12, kde.top - 12)));   // hned, ať tlačítko neujede
    }
    function postav(prvek, obsah) {
      var dok = dokument();
      zavri();
      uNeho = prvek;
      prvek.classList.add("je-otevrene");
      okenko = znacka(dok, "div", "uo");
      okenko.setAttribute("role", "dialog");
      okenko.setAttribute("aria-label", "Úprava zprávy");
      if (typeof obsah === "string") okenko.innerHTML = obsah; else okenko.appendChild(obsah);
      dok.body.appendChild(okenko);
      umisti();
      var prvni = okenko.querySelector("textarea, input:not([type=hidden]):not([type=checkbox]), button");
      if (prvni) prvni.focus({ preventScroll: true });
    }
    function komuText() { return { sportovec: "pro klienta", trener: "pro trenéra", lekar: "pro lékaře" }[kdo] || ""; }
    /* Křížek řádku, karty nebo testu, ke kterému místo patří. */
    function krizekU(u) {
      var kus = u.closest("tr, [data-kus]");
      return el(kus, "[data-vyradit]") || el(u.closest("h3, h4, .protokol"), "[data-vyradit]");
    }

    function okenkoTextu(u) {
      var dok = dokument(), druh = u.dataset.u, f = znacka(dok, "form"), pole = znacka(dok, "textarea"), akce = znacka(dok, "div", "uo-akce");
      var text = textPrvku(u);
      f.dataset.okenko = "text";
      pole.value = pole.defaultValue = text;
      pole.setAttribute("aria-label", "Text ve zprávě");
      pole.rows = Math.max(2, Math.min(9, Math.ceil(text.length / 52) + text.split("\n").length - 1));
      f.appendChild(pole);
      var cele = u.dataset.cele !== undefined && krizekU(u);         // název výsledku, testu nebo řádku
      akce.appendChild(tlacitko(dok, "Uložit", "uo-tl uo-hlavni", "uloz"));
      akce.appendChild(cele ? tlacitko(dok, CELE[cele.dataset.vyradit], "uo-tl", "vyrad-cele")
        : tlacitko(dok, u.dataset.sloupec ? "Vyřadit sloupec" : "Vyřadit ze zprávy", "uo-tl", "vyrad"));
      akce.appendChild(tlacitko(dok, "Zpět beze změny", "uo-tl", "zrus"));
      if (u.dataset.upraveno !== undefined) akce.appendChild(tlacitko(dok, "Vrátit původní znění", "uo-odkaz", "puvodni"));
      if (druh === "volba" && /\|text$/.test(u.dataset.klic)) akce.appendChild(tlacitko(dok, "Uložit pro další zprávy", "uo-odkaz", "ulozit-text"));
      f.appendChild(akce);
      if (komuText() && druh !== "volba" && druh !== "vzkaz") {
        var jen = znacka(dok, "label", "uo-jen"), box = znacka(dok, "input");
        box.type = "checkbox";
        box.name = "jen";
        box.checked = u.dataset.jen !== undefined;
        jen.appendChild(box);
        jen.appendChild(dok.createTextNode(" Jen ve zprávě " + komuText()));
        f.appendChild(jen);
      }
      postav(u, f);
      pole.setSelectionRange(text.length, text.length);
    }
    function okenkoVety(u, text, dalsi) {
      var dok = dokument(), f = znacka(dok, "form"), akce = znacka(dok, "div", "uo-akce");
      f.appendChild(znacka(dok, "p", "uo-text", text));
      (dalsi || []).forEach(function (p) { akce.appendChild(p); });
      akce.appendChild(tlacitko(dok, "Zpět beze změny", "uo-tl", "zrus"));
      f.appendChild(akce);
      postav(u, f);
    }
    function okenkoZeServeru(u, dotaz) {
      otevira = true;                        // zpráva se pod rukama nevymění
      return fetch(adresa + "?" + telo(dotaz), { credentials: "same-origin" }).then(function (r) {
        if (r.redirected) throw new Error("Nejste přihlášeni. Obnovte prosím stránku.");
        return r.text().then(function (text) { if (!r.ok) throw new Error(text); return text; });
      }).then(function (obsah) {
        otevira = false;
        postav(u, obsah);
        var nadpis = okenko.querySelector("[data-nadpis-pole]"), cele = okenko.querySelector("[data-vyrad-cele]"), x = cele && krizekU(u);
        if (x) cele.textContent = CELE[x.dataset.vyradit];
        else if (cele && !el(okenko, "[data-metrika]").dataset.metrika) cele.remove();
        if (nadpis) {
          nadpis.value = nadpis.defaultValue = textPrvku(u).replace(/^\d+\.\s+/, "");
          nadpis.select();
        }
      }).catch(function (chyba) {
        otevira = false;
        rekni(chyba instanceof TypeError ? "Okénko se nepodařilo otevřít, zkontrolujte připojení." : chyba.message);
        dozen();
      });
    }
    /* Obnovení zprávy, které počkalo na zavření okénka. */
    function dozen() {
      if (!odlozeno) return;
      var ukaz = odlozeno;
      odlozeno = null;
      obnovZpravu(ukaz.druh || ukaz.cast ? ukaz : null);
    }
    function otevri(u) {
      if (okenko) {
        if (u === uNeho) return;
        if (zmenenAleOtevreno()) return;
        zavri();
      }
      uloz();
      var dok = dokument(), druh = u.dataset.u;
      if (u.dataset.pridat !== undefined) return okenkoZeServeru(u, { okno: "pridat", za: u.dataset.pridat, pro: kdo });
      if (!druh) {
        var graf = tlacitko(dok, "Vyřadit graf", "uo-tl uo-hlavni", "vyrad-cele");
        return okenkoVety(u, "Graf kreslí aplikace z naměřených hodnot. Texty kolem něj jdou přepsat, stačí na ně kliknout.", [graf]);
      }
      if (druh === "cislo") return okenkoZeServeru(u, { okno: "cislo", klic: u.dataset.klic || "", beh: u.dataset.beh || "", pro: kdo });
      if (druh === "cast") return okenkoZeServeru(u, { okno: "cast", klic: u.dataset.klic, pro: kdo, nadpis: u.classList.contains("u-cast") ? "0" : "1" });
      if (POPISY[druh]) {
        var karta = [];
        if (druh === "karta" && nahled.dataset.karta) {
          karta = [znacka(dok, "a", "uo-tl uo-hlavni", "Opravit na kartě klienta")];
          karta[0].href = nahled.dataset.karta;
          karta[0].target = "_top";
        }
        var radek = krizekU(u);                  // dopočítané číslo nebo údaj v řádku, který vyřadit jde
        if (radek) karta.push(tlacitko(dok, CELE[radek.dataset.vyradit], "uo-tl", "vyrad-cele"));
        return okenkoVety(u, POPISY[druh], karta);
      }
      okenkoTextu(u);
    }
    function zmenenAleOtevreno() {
      if (!zmeneneOkenko()) return false;
      chybaOkenka("Nejdřív uložte tuhle změnu, nebo dejte Zpět beze změny.");
      return true;
    }

    function proved(data, ukaz) {
      var moje = verze;
      vse(okenko, "button").forEach(function (b) { b.disabled = true; });
      pis("Ukládám…");
      if (!(data instanceof FormData)) data.pro = kdo;
      return posli(data).then(function (d) {
        if (d.okenko) {
          var u = uNeho;
          prijmi(d, moje);
          postav(u, d.okenko);
          return d;
        }
        odlozeno = null;
        zavri();
        prijmi(d, moje);
        rekni(d.hlaska);
        if (d.vyrazeno) oVyrazenem(d.vyrazeno);
        return obnovZpravu(d.vyrazeno ? null : ukaz || (d.ukaz ? { cast: d.ukaz } : null)).then(function () {
          if (d.vyrazeno) oVyrazenem(d.vyrazeno, zminka(d.vyrazeno));
          return d;
        });
      }, function (chyba) {
        pis("Neuloženo", true);
        if (okenko) { vse(okenko, "button").forEach(function (b) { b.disabled = false; }); chybaOkenka(chyba.message); } else rekni(chyba.message);
      });
    }
    /* --- vyřadit ze zprávy --------------------------------------------------------------------- */
    /* Co je pryč, jde hned vrátit. Křížek platí pro všechny čtenáře, jen pro jednoho je tu odkaz. */
    function oVyrazenem(v, kde) {
      var volby = [{ text: "Vrátit", co: function () { akce({ akce: "zpet", pro: kdo }); } }];
      if (v.jen) volby.push({ text: "Vyřadit jen " + v.jen, co: function () { akce({ akce: "vyradit-jen", druh: v.druh, klic: v.klic, pro: kdo }); } });
      if (kde) volby.push({ text: "Ukázat, kde je ještě zmíněný", co: function () { posun(kde); blikni(function () { return kde.isConnected ? kde : null; }); } });
      var nazev = v.nazev.length > 80 ? v.nazev.slice(0, 78).trim() + "…" : v.nazev;
      rekni("Vyřazeno" + (v.jen ? " pro všechny čtenáře" : "") + ": " + nazev + (/[.!?…]$/.test(nazev) ? "" : "."), volby);
    }
    /* Věta, která o vyřazeném výsledku nebo testu dál mluví (nález, text, který někdo napsal). */
    function zminka(v) {
      if ((v.druh !== "ukazatel" && v.druh !== "test") || v.klic.indexOf("|") >= 0) return null;
      var bez = v.nazev.replace(/\s*\([^()]*\)$/, ""), vzor = function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); };
      var hledej = new RegExp(vzor(v.nazev) + "|" + vzor(bez) + "(?!\\s*\\()", "i");
      return vse(dokument(), "[data-u]").filter(function (u) { return u.dataset.u !== "cislo" && !u.closest(".vysvetlivka") && hledej.test(textPrvku(u)); })[0] || null;
    }
    function vyrad(x, jen) {
      var kus = x.dataset.vyradit === "cast" ? x.closest("section") || x.parentNode : x.closest("tr, details, [data-kus]") || x.parentNode;
      kus.classList.add("u-mizi");
      uloz();
      return proved({ akce: "vyradit", druh: x.dataset.vyradit, klic: x.dataset.klic, puvodni: x.dataset.nazev, jen: jen ? "1" : "" })
        .then(function (d) { if (!d) kus.classList.remove("u-mizi"); return d; });
    }

    function formularOkenka(f, tlac) {
      var data = new FormData(f), druh = f.dataset.okenko, u = uNeho;
      if (tlac && tlac.name) data.append(tlac.name, tlac.value);
      data.append("pro", kdo);
      if (druh === "text") {
        var text = f.querySelector("textarea").value.trim(), jen = f.querySelector("[name=jen]");
        if (stejne(text, textPrvku(u)) && !(jen && jen.checked && u.dataset.jen === undefined)) { zavri(); return; }
        proved({ akce: text ? "prepsat" : "vyradit", druh: u.dataset.u, klic: u.dataset.klic, text: text,
                 puvodni: u.dataset.puvodni || textPrvku(u), jen: jen && jen.checked ? "1" : "" },
               { druh: u.dataset.u, klic: u.dataset.klic });
      } else if (druh === "cast") {
        if (!zmeneneOkenko()) { zavri(); return; }
        data.append("akce", "cast");
        data.append("klic", f.dataset.klic);
        data.append("puvodni", u.dataset.puvodni || textPrvku(u).replace(/^\d+\.\s+/, ""));
        proved(data);
      } else if (druh === "cislo") {
        data.append("akce", "cislo");
        proved(data, { druh: "cislo", klic: f.dataset.metrika });
      } else {
        data.append("akce", "pridat");
        data.append("za", okenko.querySelector("[data-za]").dataset.za);
        proved(data);
      }
    }
    var stisknute = null;                    // starší iPady tlačítko u odeslání neřeknou
    function klikVOkenku(cil) {
      var b = cil.closest("button"), u = uNeho;
      stisknute = b;
      if (!b || b.type === "submit") return;
      var ma = function (jmeno) { return b.hasAttribute("data-" + jmeno); }, jen = el(okenko, "[name=jen]:checked") ? "1" : "";
      if (ma("zrus")) return zavri();
      if (ma("vyrad")) return proved(u.dataset.sloupec ? { akce: "vyradit", druh: "prvek", klic: u.dataset.sloupec, puvodni: "sloupec " + textPrvku(u), jen: jen }
        : { akce: "vyradit", druh: u.dataset.u, klic: u.dataset.klic, puvodni: u.dataset.puvodni || textPrvku(u), jen: jen });
      if (ma("vyrad-cele")) {
        var x = krizekU(u), metrika = el(okenko, "[data-metrika]");
        return x ? vyrad(x, jen) : proved({ akce: "vyradit", druh: "ukazatel", klic: metrika.dataset.metrika, jen: jen });
      }
      if (ma("puvodni")) return proved({ akce: "vratit", druh: u.dataset.u, klic: u.dataset.klic }, { druh: u.dataset.u, klic: u.dataset.klic });
      if (ma("posun")) return proved({ akce: "posunout", klic: u.dataset.klic, smer: b.dataset.posun }, { cast: u.dataset.klic, otevri: true });
      if (ma("ulozit-text")) {
        var jeho = podleKlice("cast", u.dataset.klic.split("|")[0])(dokument());
        b.disabled = true;
        return uschovej("text", jeho ? textPrvku(jeho).replace(/^\d+\.\s+/, "") : "", el(okenko, "textarea").value).then(function (d) {
          if (okenko) chybaOkenka(d.hlaska, true);
        }, function (chyba) { if (okenko) chybaOkenka(chyba.message); }).then(function () { b.disabled = false; });
      }
      if (ma("cislo-otevri")) return okenkoZeServeru(u, { okno: "cislo", klic: b.dataset.klic, beh: b.dataset.beh || "", pro: kdo });
      if (ma("druh-casti")) {
        vse(okenko, "[data-nova-cast]").forEach(function (c) { c.hidden = c.dataset.novaCast !== b.dataset.druhCasti; });
        okenko.querySelector("[data-vyber-druh]").hidden = true;
        umisti();
        var prvni = okenko.querySelector("[data-nova-cast]:not([hidden]) textarea");
        if (prvni) prvni.focus({ preventScroll: true });
      }
    }

    function naRamec() {
      var dok = dokument();
      if (!dok || dok.ftvsUprava) return;
      dok.ftvsUprava = true;
      okenko = uNeho = null;
      priprav(dok);
      if (!nahled.dataset.klikat) return;
      dok.addEventListener("click", function (e) {
        if (okenko && okenko.contains(e.target)) return klikVOkenku(e.target);
        var krizek = e.target.closest("[data-vyradit]");
        if (krizek) {
          e.preventDefault();
          if (okenko && zmenenAleOtevreno()) return;
          zavri();
          return vyrad(krizek);
        }
        var vratit = e.target.closest("[data-vratit]"), u = e.target.closest("[data-u], [data-pridat], [data-klic-prvku]");
        if (e.target.closest("a, summary") && !u) return;
        if (vratit) {
          var radek = vratit.closest("[data-druh]");
          if (okenko && zmenenAleOtevreno()) return;
          zavri();
          return proved({ akce: "vratit", druh: radek.dataset.druh, klic: radek.dataset.klic },
                        radek.dataset.druh === "cast" ? { cast: radek.dataset.klic } : { druh: radek.dataset.druh, klic: radek.dataset.klic });
        }
        if (!u) { if (okenko && !zmenenAleOtevreno()) zavri(); return; }
        e.preventDefault();
        otevri(u);
      });
      dok.addEventListener("submit", function (e) { e.preventDefault(); formularOkenka(e.target, e.submitter || stisknute); stisknute = null; });
      dok.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && okenko) { e.preventDefault(); var u = uNeho; zavri(); if (u && u.isConnected) u.focus({ preventScroll: true }); }
        if ((e.key === "Enter" || e.key === " ") && e.target.matches && e.target.matches("[data-u], [data-klic-prvku]")) { e.preventDefault(); otevri(e.target); }
      });
      dok.addEventListener("input", function (e) {
        if (!okenko || e.target.tagName !== "TEXTAREA") return;
        var bylo = okenko.offsetHeight;
        vyska(e.target);
        if (okenko.offsetHeight !== bylo) umisti();
      });
      dok.addEventListener("change", function (e) {             // uložený text do nové části
        var t = okenko && e.target.hasAttribute("data-vlozit") && vybranyText(e.target);
        if (!t) return;
        var f = e.target.form, nadpis = f.querySelector('[name="v-nadpis"]'), text = f.querySelector('[name="v-text"]');
        if (t.nadpis && (!nadpis.value.trim() || nadpis.value === nadpis.defaultValue || nadpis.value === f.dataset.nadpis)) nadpis.value = f.dataset.nadpis = t.nadpis;
        text.value = text.value.trim() && text.value !== f.dataset.text ? text.value.replace(/\s+$/, "") + "\n\n" + t.text : t.text;
        f.dataset.text = t.text;
        vyska(text);
        umisti();
      });
      okno().addEventListener("resize", function () { if (okenko) umisti(); });
    }
    if (ramec) {
      ramec.addEventListener("load", naRamec);
      if (dokument() && dokument().readyState === "complete" && dokument().body.children.length) naRamec();
    }

    /* --- tlačítka na stránce ------------------------------------------------------------------- */
    function akce(data, tlac, prubeh) {
      if (okenko && zmenenAleOtevreno()) { posun(okenko); return Promise.resolve(); }
      zavri();
      uloz();
      var puvodne = tlac ? tlac.textContent : "", moje = verze;       // co se napíše mezitím, zůstane
      if (data.akce === "napsat" && hlavni) predAI = hlavni.value;
      if (tlac) { tlac.disabled = true; if (prubeh) tlac.textContent = prubeh; }
      rekni("");
      pis("Ukládám…");
      return posli(data).then(function (d) {
        prijmi(d, moje);
        rekni(d.hlaska);
        obnovZpravu();
        return d;
      }, function (chyba) { pis("Neuloženo", true); rekni(chyba.message); }).then(function (d) {
        if (tlac && tlac.isConnected) { tlac.disabled = false; tlac.textContent = puvodne; }
        if (zpet && d) zpet.disabled = !d.zpet;
        return d;
      });
    }
    function model() { var m = form.querySelector('select[name="model"]'); return m ? m.value : ""; }
    if (zpet) zpet.addEventListener("click", function () { akce({ akce: "zpet", pro: kdo }, zpet); });
    form.addEventListener("click", function (e) {
      var b = e.target.closest("[data-akce], [data-vratit]");
      if (!b || !adresa) return;
      e.preventDefault();
      if (b.hasAttribute("data-vratit")) return akce({ akce: "vratit", druh: b.dataset.druh, klic: b.dataset.klic, pro: kdo }, b);
      if (b.dataset.akce !== "navrhnout") return akce({ akce: b.dataset.akce, model: model(), pro: kdo }, b, b.dataset.prubeh);
      var meli = vse(form, 'input[name="rada"]').map(function (i) { return i.value; });
      akce({ akce: "navrhnout", model: model(), pro: kdo }, b, b.dataset.prubeh).then(function (d) {
        var note = form.querySelector("[data-navrh-hlaska]");
        if (note && d) { note.textContent = d.hlaska || ""; note.hidden = !d.hlaska; }
        vse(form, 'input[name="rada"]').forEach(function (i) { if (meli.indexOf(i.value) < 0) i.closest(".vyber").classList.add("je-nove"); });
      });
    });

    /* --- uložené texty: vložit dřívější, uložit tenhle pro další zprávy ------------------------- */
    function vybranyText(vyber) {
      var o = vyber.options[vyber.selectedIndex];
      return o && o.value ? { nadpis: o.dataset.nadpis || "", text: o.dataset.text || "" } : null;
    }
    function uschovej(druh, nadpis, text) {
      return posli({ akce: "ulozit-text", druh: druh, nadpis: nadpis, text: text, pro: kdo });
    }
    var ulozene = form.querySelector("[data-ulozene]");
    function jdeUlozit() {                                   // prázdné pole nemá co uložit
      if (ulozene) ulozene.querySelector("[data-ulozit-text]").hidden = !vlastni.value.trim();
    }
    if (ulozene && adresa) {
      jdeUlozit();
      var vyberTextu = ulozene.querySelector("[data-vlozit]"), stavTextu = ulozene.querySelector("[data-ulozit-stav]");
      var rekniTam = function (text, spatne) {
        stavTextu.textContent = text;
        stavTextu.hidden = !text;
        stavTextu.classList.toggle("je-spatne", !!spatne);
      };
      vyberTextu.addEventListener("change", function () {
        var t = vybranyText(vyberTextu), seznam = !!form.querySelector("[data-nabidka]"), mam = radky(vlastni.value);
        vyberTextu.selectedIndex = 0;
        if (!t) return;
        // doporučení jsou po řádcích, co už v poli je, se nepřidá podruhé
        var nove = seznam ? t.text.split("\n").filter(function (r) { return r.trim() && mam.indexOf(radky(r)[0]) < 0; })
          : stejne(vlastni.value, t.text) ? [] : [t.text];
        if (!nove.length) return rekniTam("Tenhle text už v poli je.");
        rekniTam("");
        vlastni.value = vlastni.value.replace(/\s+$/, "") + (vlastni.value.trim() ? "\n" : "") + nove.join("\n");
        vyska(vlastni);
        jdeUlozit();
        hnedRady();
        var prvni = radky(nove[0])[0];
        kRadam(function (dok) { return vse(dok, '[data-u="vlastni"], [data-u="vzkaz"]').filter(function (u) { return u.textContent.indexOf(prvni) >= 0; })[0] || null; });
        zmeneno("custom_note", true);
      });
      ulozene.querySelector("[data-ulozit-text]").addEventListener("click", function () {
        var b = this;
        b.disabled = true;
        uschovej(ulozene.dataset.ulozene, "", vlastni.value).then(function (d) {
          vyberTextu.innerHTML = d.ulozene;
          vyberTextu.hidden = false;
          rekniTam(d.hlaska);
        }, function (chyba) { rekniTam(chyba.message, true); }).then(function () { b.disabled = false; });
      });
      vlastni.addEventListener("input", function () { rekniTam(""); jdeUlozit(); });
    }

    /* Text od AI se píše na pozadí; vloží se, jen když do pole mezitím nikdo nepsal. */
    var ceka = false, predAI = hlavni ? hlavni.value : "";
    function cekejNaText() {
      var p = form.querySelector("[data-pise]"), pred = predAI;
      if (ceka) return;
      ceka = true;
      if (p) { p.hidden = false; p.textContent = p.dataset.pise; }
      (function ptej() {
        setTimeout(function () {
          posli({ akce: "stav", pro: kdo }).then(function (d) {
            if (d.pise) return ptej();
            ceka = false;
            var psal = hlavni && !stejne(hlavni.value, pred);
            if (p) p.textContent = psal ? "AI dopsala, váš text ale zůstal. Její znění je dole ve Víc možností."
              : stejne(d.summary, pred) ? "AI text nezměnila." : "Text napsala AI. Přečtěte ho a opravte, co nesedí.";
            prijmi(d, psal ? -1 : undefined);
            html(form.querySelector("[data-historie-textu]"), d.historie);
            obnovZpravu({ druh: "hlavni", klic: "text" });
          }, function () { ptej(); });
        }, 3000);
      })();
    }
    if (adresa && form.querySelector("[data-pise]:not([hidden])")) cekejNaText();
    var cekaCasti = null;                                   // návrh částí od AI se taky píše na pozadí
    function cekejNaCasti() {
      clearTimeout(cekaCasti);
      cekaCasti = setTimeout(function () { posli({ akce: "stav", pro: kdo }).then(function (d) { prijmi(d); }, cekejNaCasti); }, 5000);
    }
    if (adresa && form.querySelector("[data-navrh-casti] [role=status]")) cekejNaCasti();

    /* Čtenář: jiná podoba téže zprávy, vykreslí ji server. */
    vse(nahled, "[data-ctenar]").forEach(function (tlac) {
      tlac.addEventListener("click", function () {
        if (okenko && zmenenAleOtevreno()) return;
        zavri();
        kdo = tlac.dataset.ctenar;
        vse(nahled, "[data-ctenar]").forEach(function (t) {
          t.classList.toggle("je-ted", t === tlac);
          t.setAttribute("aria-pressed", t === tlac ? "true" : "false");
        });
        uloz();
        fronta.then(nacti);
      });
    });
    var rozbal = nahled.querySelector("[data-rozbal]");
    if (rozbal) rozbal.addEventListener("click", function () {
      var je = nahled.classList.toggle("je-otevrena");
      rozbal.textContent = je ? "Schovat zprávu" : "Ukázat zprávu";
      rozbal.setAttribute("aria-expanded", je ? "true" : "false");
    });

    /* Pole roste s textem, ať je vidět celý. */
    function vyska(pole) { pole.style.height = "auto"; pole.style.height = pole.scrollHeight + 2 + "px"; }
    [hlavni, vlastni].forEach(function (pole) {
      if (!pole) return;
      pole.addEventListener("input", function () { vyska(pole); });
      vyska(pole);
    });

    /* Odchod: co se ještě neuložilo, se pošle; prohlížeč se zeptá, jen když to nejde. */
    var odesila = false;
    form.addEventListener("submit", function (e) {
      if (okenko && zmenenAleOtevreno()) {
        e.preventDefault();
        e.stopImmediatePropagation();
        nahled.classList.add("je-otevrena");
        nahled.scrollIntoView({ block: "nearest" });
        posun(okenko);
        return;
      }
      odesila = true;
    }, true);
    window.addEventListener("pagehide", function () { if (!odesila) uloz(); });
    window.addEventListener("beforeunload", function (e) {
      if (!odesila && (neulozeno || zmeneneOkenko())) { e.preventDefault(); e.returnValue = ""; }
    });

    var dotaz = document.getElementById("dotaz");
    if (dotaz) { dotaz.scrollIntoView({ block: "center" }); dotaz.focus({ preventScroll: true }); }
  });
})();
