/*
 * Asistentka: panel (co teď · zeptat se · provedu vás), ukázání místa šipkou a průvodce
 * krok za krokem přes více stránek.
 *
 * Nic neodesílá kromě dotazu, který uživatel sám napíše (HTMX formulář v panelu).
 * Kroky právě otevřené stránky čte přímo ze stránky (značka {% steps %}) – zůstávají
 * v prohlížeči. Stav (otevřený panel, záložka, průvodce, co ukázat po načtení stránky)
 * je v sessionStorage, takže přežije přechod na jinou stránku a skončí se zavřením okna.
 *
 * Průvodce nikdy neřekne „jděte někam“: stránku kroku otevře sám a šipkou ukáže na
 * přesný prvek. Sám nic neukládá – kliká uživatel; po jeho kliknutí jde průvodce dál.
 * Odbočka (krok s „side“) je mimo hlavní řadu a číslování. Jde se na ni tlačítkem z karty
 * kroku, nebo když tam uživatel dojde sám (klient, který v aplikaci ještě není), anebo
 * sama od sebe, když krok za ní nemá na co ukázat a ona ano (den bez testů → přidat test).
 */
(function () {
  "use strict";

  var OPEN = "asist-otevreno", TAB = "asist-zalozka", SHOW = "asist-ukaz", TOUR = "asist-pruvodce";
  var CLICK = "kliknout", FILL = "vyplnit";
  var LABEL = { kliknout: "Klikněte sem", vyplnit: "Vyplňte tady", podivat: "Tady" };
  // když krok nejde ukázat na vlastním záznamu, průvodce řekne, na čem ukazuje
  var EXAMPLE = {
    den: "Ukazuji na posledním testovacím dni.",
    provedeni: "Ukazuji na testu z posledního testovacího dne.",
    zprava: "Ukazuji na posledním konceptu zprávy.",
    pravidlo: "Ukazuji na posledním uloženém pravidle.",
    karta: "Ukazuji na poslední rozpracované kartě.",
    "krok-karty": "Ukazuji na poslední rozpracované kartě.",
    revize: "Ukazuji na poslední rozpracované kartě.",
    souhrn: "Ukazuji na poslední rozpracované kartě.",
    davka: "Ukazuji na posledním nahraném souboru.",
    klient: "Ukazuji na posledním založeném klientovi.",
    produkt: "Ukazuji na produktu, který je na řadě.",
    vysledek: "Ukazuji na výsledku, který je na řadě.",
    clanek: "Ukazuji na posledním přečteném článku."
  };
  var ARROW = '<svg class="asist-sipka" viewBox="0 0 24 24" aria-hidden="true">' +
              '<path d="M12 2.5 21 12.5h-5.5V21.5h-7V12.5H3z" fill="currentColor" stroke="#fff" ' +
              'stroke-width="1.6" stroke-linejoin="round" paint-order="stroke"/></svg>';

  function save(key, value) {
    try {
      if (value === null) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, JSON.stringify(value));
    } catch (e) { /* soukromé okno bez úložiště – asistentka funguje, jen si nic nepamatuje */ }
  }
  function read(key) {
    try { return JSON.parse(sessionStorage.getItem(key)); } catch (e) { return null; }
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;
    return node;
  }
  // Na velkém monitoru (od 1720 px) se stránka vedle panelu zúží a obojí je vidět naráz.
  // Na menším by zúžená stránka byla stísněná (rozvržení se řídí šířkou okna), proto ji
  // panel překrývá a při ukazování místa se zavře.
  var WIDE = 1720;
  function overlay() { return window.innerWidth < WIDE; }

  document.addEventListener("DOMContentLoaded", function () {
    var root = document.getElementById("asistentka");
    if (!root) return;
    var content = document.getElementById("asist-obsah");
    var launcher = root.querySelector(".asist-tlacitko");
    var loaded = false;

    // --- panel ---------------------------------------------------------------------
    function load() {
      loaded = true;
      var url = root.dataset.panel + "?stranka=" + encodeURIComponent(root.dataset.stranka || "");
      if (window.htmx) window.htmx.ajax("GET", url, { target: "#asist-obsah", swap: "innerHTML" });
    }
    function shift(on) {
      document.documentElement.classList.toggle("asist-otevrena", on);
      window.dispatchEvent(new Event("resize"));          // grafy se přepočítají na novou šířku
    }
    function open() {
      root.classList.add("je-otevrena");
      shift(true);
      save(OPEN, 1);
      if (!loaded) load(); else pageSteps();
    }
    function close() {
      root.classList.remove("je-otevrena");
      shift(false);
      save(OPEN, null);
    }
    function tab(name) {
      var found = false;
      content.querySelectorAll("[data-asist-obsah]").forEach(function (section) {
        var on = section.dataset.asistObsah === name;
        section.hidden = !on;
        found = found || on;
      });
      if (!found) return tab("ted");
      content.querySelectorAll("[data-asist-zalozka]").forEach(function (button) {
        button.classList.toggle("je-aktivni", button.dataset.asistZalozka === name);
      });
      save(TAB, name);
    }
    document.body.addEventListener("htmx:afterSwap", function (event) {
      // dočasná poznámka v rozhovoru („ještě píšu…“, „napište otázku“) po chvíli zmizí
      content.querySelectorAll("[data-asist-docasne]:not([data-asist-mizi])").forEach(function (note) {
        note.setAttribute("data-asist-mizi", "");
        window.setTimeout(function () { note.remove(); }, 7000);
      });
      if (event.target !== content) return;
      tab(read(TAB) || "ted");
      pageSteps();
    });

    // --- kroky právě otevřené stránky (ze stránky, nikam se neposílají) -----------
    function pageSteps() {
      var box = document.getElementById("asist-stranka");
      var list = document.getElementById("asist-stranka-kroky");
      if (!box || !list) return;
      list.textContent = "";
      var count = 0;
      // krok, který už panel ukazuje v částech níž (Přehled = denní postup), se neopakuje
      var known = {};
      content.querySelectorAll('[data-asist-obsah="ted"] .asist-text').forEach(function (p) {
        known[p.textContent.trim()] = true;
      });
      document.querySelectorAll("[data-asist-postup]").forEach(function (section) {
        section.querySelectorAll("[data-asist-krok]").forEach(function (item) {
          if (item.dataset.hotovo === "1" || count >= 6 || known[item.dataset.text.trim()]) return;
          count += 1;
          var entry = el("article", "asist-polozka");
          entry.appendChild(el("h4", "", item.dataset.nazev +
            (item.dataset.volitelne === "1" ? " (volitelné)" : "")));
          entry.appendChild(el("p", "asist-text", item.dataset.text));
          var button = el("button", "btn btn-sm btn-primary", "Ukázat na stránce");
          button.type = "button";
          button.addEventListener("click", function () {
            if (overlay()) close();
            showAt(item, { text: section.dataset.asistPostup + ": " + item.dataset.nazev });
          });
          entry.appendChild(button);
          list.appendChild(entry);
        });
      });
      box.hidden = count === 0;
    }

    // --- ukazatel: rámeček, šipka a popisek u přesného prvku ------------------------
    var marked = null, pointer = null;
    function clearShow() {
      if (marked) marked.classList.remove("asist-zde", "asist-zde-velke");
      if (pointer) pointer.remove();
      marked = pointer = null;
    }
    // selektor, nebo víc selektorů oddělených „ || “ – platí první, který na stránce je
    function find(selector) {
      if (!selector) return null;
      if (typeof selector !== "string") return selector;
      var options = selector.split(" || ");
      var anchor = /^#[A-Za-z][\w-]*$/.test(window.location.hash) ? window.location.hash : "";
      for (var i = 0; i < options.length; i++) {
        // „{kotva}“ = prvek, na který míří adresa stránky (řádek právě uloženého záznamu)
        if (options[i].indexOf("{kotva}") >= 0 && !anchor) continue;
        try {
          var node = document.querySelector(options[i].replace("{kotva}", anchor));
          if (node) return node;
        } catch (e) { /* neplatný selektor – zkusit další */ }
      }
      return null;
    }
    function visible(node) {
      // sbalené <details> rozbalit (i když je cílem ono samo); jinak neviditelný prvek ukázat nejde
      if (node.tagName === "DETAILS") node.open = true;
      var details = node.closest("details:not([open])");
      while (details) { details.open = true; details = details.parentElement.closest("details:not([open])"); }
      return node.getClientRects().length > 0;
    }
    function tall(node) { return node.getBoundingClientRect().height > window.innerHeight * 0.55; }
    // spodní okraj horní lišty aplikace – nad ní šipka být nemá
    function topEdge() {
      var bar = document.querySelector(".app-topbar");
      return bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
    }
    function placePointer() {
      if (!marked || !pointer || !document.contains(marked)) return;
      var rect = marked.getBoundingClientRect();
      var page = document.documentElement;
      var arrow = pointer.querySelector(".asist-sipka");
      pointer.classList.remove("je-pod", "je-nad", "je-uvnitr");
      arrow.style.marginLeft = "";
      var width = pointer.offsetWidth, height = pointer.offsetHeight;
      var half = (arrow.getBoundingClientRect().width || 40) / 2;
      // Pod prvek (šipka nahoru), nebo nad něj (šipka dolů); u velkého prvku k jeho začátku.
      // U pole k vyplnění raději nad – pod polem se otevírá nabídka a je tam další pole.
      var fitsBelow = rect.bottom + height + 10 <= window.innerHeight;
      var fitsAbove = rect.top - height - 10 >= 0;
      var prefer = pointer.dataset.vynutit || pointer.dataset.strana;
      var side = prefer === "nad" ? (fitsAbove || !fitsBelow ? "nad" : "pod")
                                  : (fitsBelow || !fitsAbove ? "pod" : "nad");
      // velký blok: šipka nad jeho začátkem, ať nezakrývá obsah; nevejde-li se tam (nebo je
      // tam karta průvodce), tak uvnitř bloku
      if (tall(marked)) {
        side = rect.top - height - 6 >= topEdge() && pointer.dataset.vynutit !== "pod" ? "nad" : "uvnitr";
      }
      pointer.classList.add("je-" + side);
      // kam šipka míří: na střed; u širokého pole kus od levého okraje (ať nezakryje jeho
      // popisek), u velkého bloku k jeho levému rohu
      var aim = rect.width <= 420 ? rect.left + rect.width / 2 : rect.left + (tall(marked) ? 44 : 160);
      var left = Math.max(8, Math.min(aim - half, page.clientWidth - width - 8));
      arrow.style.marginLeft = Math.max(0, Math.min(aim - half - left, width - 2 * half)) + "px";
      var top = side === "pod" ? rect.bottom + 6 : side === "nad" ? rect.top - height - 6 : rect.top + 10;
      pointer.style.left = (left + window.scrollX) + "px";
      pointer.style.top = Math.max(4, top + window.scrollY) + "px";
    }
    // Ukáže na prvek: rámeček, šipka, popisek. options: label (krátký pokyn), text (delší
    // vysvětlení), dismiss (tlačítko Rozumím), side (raději „nad“ / „pod“ prvkem),
    // strict (bez náhradního místa).
    function showAt(target, options) {
      options = options || {};
      clearShow();
      var node = find(target) || (options.strict ? null : find("#pruvodce") || find("main h1"));
      if (!node || !visible(node)) return false;
      marked = node;
      node.classList.add("asist-zde");
      node.classList.toggle("asist-zde-velke", tall(node));     // víc místa nad blokem pro šipku
      node.scrollIntoView({ block: tall(node) ? "start" : "center", behavior: "smooth" });
      pointer = el("div", "asist-ukazatel no-print" + (options.dismiss === false ? " je-pruvodce" : ""));
      pointer.dataset.strana = options.side || "pod";
      pointer.innerHTML = ARROW;
      var body = el("div", "asist-ukazatel-text");
      body.appendChild(el("strong", "", options.label || LABEL.podivat));
      if (options.text) body.appendChild(el("span", "", options.text));
      if (options.dismiss !== false) {
        var ok = el("button", "", "Rozumím");
        ok.type = "button";
        ok.addEventListener("click", clearShow);
        body.appendChild(ok);
      }
      pointer.appendChild(body);
      document.body.appendChild(pointer);
      placePointer();
      return true;
    }

    // odkaz „… a ukázat“: cílová stránka místo ukáže po načtení
    document.addEventListener("click", function (event) {
      var link = event.target.closest("a[data-asist-ukaz]");
      if (!link) return;
      var url = new URL(link.href, window.location.href);
      var data = { path: url.pathname, selector: link.dataset.asistUkaz || "",
                   text: link.dataset.asistText || "" };
      if (url.pathname === window.location.pathname && url.search === window.location.search) {
        event.preventDefault();                       // jsme na té stránce – ukázat hned
        if (overlay()) close();
        showAt(data.selector, { text: data.text });
        return;
      }
      save(SHOW, data);
      if (overlay()) save(OPEN, null);                // ať panel na další stránce místo nezakryje
    });

    // --- kam s kartou průvodce a tlačítkem asistentky --------------------------------
    var card = null, settle = null, poll = null, ticking = false;
    function overlaps(a, b) {
      return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
    }
    // lišta s tlačítky přilepená u spodního okraje (Uložit hodnoty…) – nesmí zůstat zakrytá
    function stickyBar() {
      var bars = document.querySelectorAll("main .sticky");
      for (var i = bars.length - 1; i >= 0; i--) {
        if (!/(^|\s)bottom-/.test(bars[i].className)) continue;
        var rect = bars[i].getBoundingClientRect();
        if (rect.height && rect.top < window.innerHeight && rect.bottom > window.innerHeight - 48) return rect;
      }
      return null;
    }
    function above(bar) { return Math.round(window.innerHeight - bar.top + 8) + "px"; }
    // Tlačítko asistentky a karta průvodce jsou dole. Je-li tam lišta s tlačítky, posadí se
    // nad ni. Kdyby karta zakryla ukazované místo, přesune se nahoru; kdyby zakryla jen
    // šipku, dá se šipka na druhou stranu prvku.
    function placeCard() {
      var bar = stickyBar();
      if (launcher) launcher.style.bottom = bar ? above(bar) : "";
      var ear = root.querySelector("[data-asist-ucho]");          // ukazatel poslechu (hlas)
      if (ear) ear.style.bottom = bar ? "calc(" + above(bar) + " + 3.9rem)" : "";
      if (!card) return;
      card.classList.remove("je-nahore");
      card.style.bottom = bar ? above(bar) : "";
      if (!marked || !document.contains(marked)) return;
      function side(name) {
        if (!pointer) return;
        if (name) pointer.dataset.vynutit = name; else delete pointer.dataset.vynutit;
        placePointer();
      }
      function covers(node) { return !!node && overlaps(card.getBoundingClientRect(), node.getBoundingClientRect()); }
      function toTop() { card.style.bottom = ""; card.classList.add("je-nahore"); }
      side("");
      var room = marked.getBoundingClientRect().top > card.getBoundingClientRect().height + 28;
      if (covers(marked)) {
        if (room) toTop();
      } else if (covers(pointer)) {
        var other = pointer.classList.contains("je-pod") ? "nad" : "pod";
        side(other);
        if (covers(pointer) || !pointer.classList.contains("je-" + other)) {
          side("");
          if (room) toTop();
        }
      }
      // karta nahoře nesmí zakrýt šipku nad prvkem
      if (card.classList.contains("je-nahore") && covers(pointer)) side("pod");
    }
    function placeSoon() {
      window.clearTimeout(settle);
      settle = window.setTimeout(function () { placePointer(); placeCard(); }, 140);   // až dojede posouvání
    }
    window.addEventListener("scroll", function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(function () { ticking = false; placePointer(); });
      }
      placeSoon();
    }, { passive: true });
    window.addEventListener("resize", placeSoon);

    // --- průvodce krok za krokem ---------------------------------------------------
    function matches(step) {
      try { return new RegExp(step.path).test(window.location.pathname); } catch (e) { return false; }
    }
    function shown(selector) {
      var node = find(selector);
      return node && visible(node) ? node : null;
    }
    function stopPoll() {
      if (poll) window.clearInterval(poll);
      poll = null;
    }
    // Další a předchozí krok: z hlavního kroku se odbočka přeskakuje, uvnitř ní se jde po jednom.
    function stepAfter(state, index) {
      var i = index + 1;
      if (!state.steps[index].side) while (i < state.steps.length && state.steps[i].side) i += 1;
      return i;
    }
    function stepBefore(state, index) {
      var i = index - 1;
      if (!state.steps[index].side) while (i > 0 && state.steps[i].side) i -= 1;
      return i;
    }
    // odbočka před krokem, která má na otevřené stránce co ukázat (den bez testů → přidat test)
    function prepared(state, index) {
      var first = index;
      while (first > 0 && state.steps[first - 1].side) first -= 1;
      for (; first < index; first++) {
        if (matches(state.steps[first]) && shown(state.steps[first].target)) return first;
      }
      return -1;
    }
    // co je v poli, jehož vyplnění krok splní (vybraný klient, zvolený soubor)
    function value(selector) {
      var field = find(selector);
      return field ? field.value || (field.files && field.files.length ? "soubor" : "") : "";
    }
    function removeCard() {
      if (card) card.remove();
      card = null;
    }
    function endTour() {
      save(TOUR, null);
      stopPoll();
      clearShow();
      removeCard();
      placeSoon();
      announce(null);
    }
    // Hlas (static/js/asistentka-hlas.js, jen když je zapnutý v nastavení) se dozví, jaký krok
    // je na stránce – přečte ho a ví, co zopakovat. Poslední krok zůstává i u tlačítka
    // asistentky, protože hlas se zavádí až po prvním vykreslení průvodce.
    function announce(step) {
      root.asistKrok = step;
      document.dispatchEvent(new CustomEvent("asist:krok", { detail: step || {} }));
    }
    // záznamy, na kterých uživatel v průvodci byl – Zpět i Další se vracejí na tentýž
    function remember(state) {
      var before = {};
      state.urls = state.urls || {};
      state.steps.forEach(function (step) {
        if (!step.kind || !matches(step) || step.path in before) return;   // víc kroků téhož druhu
        before[step.path] = state.urls[step.path];
        state.urls[step.path] = window.location.pathname;
      });
      return before;
    }
    // odkaz na otevřené stránce, který vede na stránku kroku (test v testovacím dni…)
    function linkTo(step) {
      var links = document.querySelectorAll("main a[href]");
      for (var i = 0; i < links.length; i++) {
        var url;
        try { url = new URL(links[i].href, window.location.href); } catch (e) { continue; }
        if (url.origin !== window.location.origin || !links[i].getClientRects().length) continue;
        try { if (new RegExp(step.path).test(url.pathname)) return url.pathname + url.search; } catch (e) { return ""; }
      }
      return "";
    }
    function goTo(index, back) {
      var state = read(TOUR);
      if (!state) return;
      if (index >= state.steps.length) { endTour(); return; }
      // Zpět a krok dál z odbočky (uživatel ji přeskočil): ukázat krok tak, jak je – bez
      // samočinného přeskakování a bez návratu do odbočky
      var skipped = index > state.index && !!state.steps[state.index].side;
      state.index = Math.max(0, index);
      state.seen = -1;                  // krok zvolený tlačítkem: nepřeskakovat
      state.opened = -1;
      state.back = !!back || skipped;
      state.note = state.wait = "";
      save(TOUR, state);
      renderTour();
    }
    function startTour(key) {
      var data = document.getElementById("asist-pruvodci-data");
      var tours = {};
      try { tours = JSON.parse(data.textContent); } catch (e) { return; }
      if (!tours[key]) return;
      save(TOUR, { key: key, title: tours[key].title, steps: tours[key].steps,
                   index: tours[key].start || 0, from: tours[key].start || 0,
                   note: tours[key].note || "", seen: -1, opened: -1, urls: {} });
      close();
      renderTour();
    }

    // Stránku kroku otevře průvodce sám: pevná adresa, záznam, na kterém uživatel byl,
    // odkaz na otevřené stránce, nakonec poslední záznam, na který účet smí (ze serveru).
    function openStep(state) {
      var index = state.index, step = state.steps[index];
      function go(url, note) {
        state.opened = index;
        if (note) state.note = note;
        save(TOUR, state);
        window.location.href = url;
      }
      if (state.opened === index) {       // otevřeno, ale aplikace přesměrovala jinam – ukázat tady
        state.seen = index;
        save(TOUR, state);
        draw(state);
        return;
      }
      var url = step.url || (state.urls || {})[step.path] || linkTo(step);
      if (url) { go(url); return; }
      if (!step.kind || !root.dataset.priklad) { stuck(state); return; }
      window.fetch(root.dataset.priklad.replace("DRUH", step.kind), { credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.json() : { url: "" }; })
        .then(function (found) {
          if (found.url) go(found.url, EXAMPLE[step.kind] || "Ukazuji na posledním záznamu.");
          else stuck(state);
        })
        .catch(function () { stuck(state); });
    }
    // Krok nemá na čem ukázat (žádný záznam ještě není): zůstat tam, kde záznam vzniká –
    // u prvního kroku té stránky (nejdřív vyplnit, pak teprve tlačítko).
    function stuck(state) {
      for (var j = state.index - 1; j >= 0; j--) {
        if (matches(state.steps[j])) {
          // krok před tím nemá na co ukázat a odbočka před ním ano (den bez testů → přidat test)
          var detour = state.steps[j].side || shown(state.steps[j].target) ? -1 : prepared(state, j);
          if (detour >= 0) j = detour;
          else while (j > 0 && matches(state.steps[stepBefore(state, j)])) j = stepBefore(state, j);
          state.index = j;
          state.seen = j;
          state.wait = "Další krok zatím nemá na čem ukázat – nejdřív je potřeba tohle.";
          save(TOUR, state);
          draw(state);
          return;
        }
      }
      state.seen = state.index;
      save(TOUR, state);
      draw(state);
    }

    function renderTour() {
      var state = read(TOUR);
      removeCard();
      clearShow();
      stopPoll();
      if (!state || !state.steps || !state.steps.length) return;
      var before = remember(state);
      var index = state.index, step = state.steps[index];
      if (!matches(step)) {
        if (state.seen === index) {
          // uživatel krok udělal (klikl na ukázané místo) a aplikace ho posunula – jdeme s ním
          for (var k = index + 1; k < state.steps.length; k++) {
            if (matches(state.steps[k])) { index = k; break; }
          }
          // … i do odbočky, která je v řadě dřív (odkaz „Založit nového klienta“ ve formuláři)
          for (k = 0; index === state.index && k < index; k++) {
            if (state.steps[k].side && matches(state.steps[k]) && shown(state.steps[k].target)) index = k;
          }
          // Je na stránce, která do průvodce nepatří: průvodce ho netahá zpět, počká a nabídne
          // pokračování. Z odbočky se pokračuje krokem, ze kterého vede (přístroj přidaný
          // průvodcem aplikace → zpět na Import → „Vyberte soubor“).
          if (index === state.index) {
            while (index > 0 && index !== (state.from || 0) && state.steps[index].side) index -= 1;
            state.index = index;
            state.seen = index;
            save(TOUR, state);
            paused(state);
            return;
          }
        }
      } else if (state.seen === index && step.kind && before[step.path] &&
                 before[step.path] !== window.location.pathname) {
        // jiný záznam téhož druhu (další test po „Uložit a další“) – jeho kroky od začátku
        while (index > 0 && state.steps[index - 1].path === step.path) index -= 1;
      }
      state.index = index;
      step = state.steps[index];
      if (!matches(step)) { save(TOUR, state); openStep(state); return; }
      state.opened = -1;
      if (!state.back && state.seen === index) {
        // Krok před tímhle (na téže stránce) přestal platit – po nezdařeném nahrání soubor
        // zmizel, výběr klienta je zrušený → zpět k němu.
        for (var b = stepBefore(state, index); b >= 0 && matches(state.steps[b]); b = stepBefore(state, b)) {
          if (state.steps[b].ready && !value(state.steps[b].ready) && shown(state.steps[b].target)) {
            state.index = b;
            state.seen = b;
            state.wait = "Tenhle krok je potřeba udělat znovu.";
            save(TOUR, state);
            draw(state);
            return;
          }
        }
      }
      // Po kliknutí je hotové i to, co by jinak následovalo (jasný soubor se uložil bez ptaní):
      // rovnou na poslední krok téže stránky.
      if (!state.back && state.seen === index && step.done && shown(step.done)) {
        for (var last = state.steps.length - 1; last > index; last--) {
          if (matches(state.steps[last])) { save(TOUR, state); goTo(last); return; }
        }
      }
      var following = stepAfter(state, index), next = state.steps[following];
      if (!state.back && next && step.ready && value(step.ready)) {
        save(TOUR, state);
        goTo(following);                  // krok je už splněný (klient vybraný z adresy) → dál
        return;
      }
      if (!state.back && !step.side && !shown(step.target)) {
        // krok nemá na co ukázat, ale odbočka před ním ano (den bez testů → nejdřív přidat test)
        var prepare = prepared(state, index);
        if (prepare >= 0) {
          state.index = prepare;
          state.seen = prepare;
          save(TOUR, state);
          renderTour();
          return;
        }
      }
      // krok tu už nemá co ukázat (uloženo, hotovo) a další krok na téže stránce ano → dál
      if (!state.back && !shown(step.target) && next && matches(next) && shown(next.target)) {
        state.index = following;
        state.seen = following;
        save(TOUR, state);
        renderTour();
        return;
      }
      state.back = false;
      state.seen = index;
      save(TOUR, state);
      draw(state);
    }

    function head(state) {
      card = el("div", "asist-krok no-print");
      card.setAttribute("role", "dialog");
      card.setAttribute("aria-label", "Průvodce: " + state.title);
      var top = el("div", "asist-krok-hlava");
      top.appendChild(el("strong", "", "Asistentka provádí"));
      var side = state.steps[state.index].side, total = 0, number = 0;
      state.steps.forEach(function (step, i) {
        if (step.side) return;            // odbočka se do kroků nepočítá
        total += 1;
        if (i <= state.index) number = total;
      });
      top.appendChild(el("span", "", state.title + " · " + (side || "krok " + number + " z " + total)));
      card.appendChild(top);
    }
    function paused(state) {
      var step = state.steps[state.index];
      head(state);
      card.appendChild(el("h4", "", "Průvodce čeká"));
      card.appendChild(el("p", "", "Tahle stránka do průvodce nepatří. Až tu budete hotovi, vrátím vás ke kroku „" +
                                   step.title + "“."));
      var buttons = el("div", "asist-krok-tlacitka");
      var back = el("button", "btn btn-sm btn-primary", "Pokračovat v průvodci");
      back.type = "button";
      back.addEventListener("click", function () { goTo(state.index); });
      var stop = el("button", "asist-konec", "Ukončit průvodce");
      stop.type = "button";
      stop.addEventListener("click", endTour);
      buttons.appendChild(back);
      buttons.appendChild(stop);
      card.appendChild(buttons);
      document.body.appendChild(card);
      placeSoon();
      announce({ key: state.key + ":ceka", text: "Průvodce čeká. Až tu budete hotovi, řekněte pokračovat." });
    }

    function draw(state) {
      var index = state.index, step = state.steps[index];
      var following = stepAfter(state, index), last = following >= state.steps.length;
      var target = matches(step) ? shown(step.target) : null;
      var choose = !!target && target.tagName === "SELECT";      // rozbalovací seznam: „vyberte“
      removeCard();
      head(state);
      card.appendChild(el("h4", "", step.title));
      // Chybová hláška aplikace bývá nahoře mimo okno (průvodce posouvá na ukazované místo) –
      // zopakovat ji v kartě. Čte se jen ze stránky, nikam se neukládá.
      var notices = [];
      document.querySelectorAll('main [data-hlaska~="error"]').forEach(function (node) {
        var text = node.textContent.replace(/\s+/g, " ").trim();
        if (text) notices.push(text.length > 280 ? text.slice(0, 277) + "…" : text);
      });
      if (notices.length) card.appendChild(el("p", "asist-krok-kde", "Aplikace hlásí: " + notices.slice(0, 2).join(" ")));
      if (state.wait) card.appendChild(el("p", "asist-krok-kde", state.wait));
      if (state.note) card.appendChild(el("p", "asist-krok-pozn", state.note));
      var spoken = [step.title + ".", state.wait, state.note, step.text];
      card.appendChild(el("p", "", step.text));
      if (target && step.action === CLICK) {
        card.appendChild(el("p", "asist-krok-pokyn", "Klikněte na místo, kam ukazuje šipka – pak pokračuji sama."));
      } else if (target && step.action === FILL) {
        card.appendChild(el("p", "asist-krok-pokyn", !step.ready ? "Vyplňte to a pak dejte Další."
          : choose ? "Vyberte ze seznamu – jakmile to bude, pokračuji sama."
                   : "Vyplňte to – jakmile to bude, pokračuji sama."));
      }
      if (state.wait || state.note) {       // jednorázové věty – příště už ne
        state.wait = state.note = "";
        save(TOUR, state);
      }
      var buttons = el("div", "asist-krok-tlacitka");
      function button(label, cls, action) {
        var b = el("button", cls, label);
        b.type = "button";
        b.addEventListener("click", action);
        buttons.appendChild(b);
      }
      // na kroku, kterým průvodce začal, není kam zpět
      if (index > 0 && index !== (state.from || 0)) {
        button("Zpět", "btn btn-sm", function () { goTo(stepBefore(state, index), true); });
      }
      var link = target && step.action === CLICK && target.tagName === "A" && target.href;
      if (link) {
        // kliknutí na odkaz je jen otevření stránky – to průvodce udělat smí
        button(last ? "Hotovo" : "Další", "btn btn-sm btn-primary", function () { window.location.href = target.href; });
      } else if (target && step.action === CLICK) {
        // tlačítko něco uloží nebo založí – to dělá jen uživatel; krok jde přeskočit
        if (!last) button("Přeskočit", "btn btn-sm", function () { goTo(following); });
        else button("Hotovo", "btn btn-sm btn-primary", endTour);
      } else {
        button(last ? "Hotovo" : "Další", "btn btn-sm btn-primary", function () { goTo(following); });
      }
      // odbočka hned za krokem: „Klient ještě není v aplikaci“
      var detour = state.steps[index + 1];
      if (step.offer && detour && detour.side) {
        button(step.offer, "btn btn-sm", function () { goTo(index + 1); });
      }
      button("Ukončit průvodce", "asist-konec", endTour);
      card.appendChild(buttons);
      document.body.appendChild(card);
      var instruction = card.querySelector(".asist-krok-pokyn");
      if (instruction) spoken.push(instruction.textContent);
      announce({ key: state.key + ":" + index, text: spoken.filter(Boolean).join(" ") });
      showAt(target, { label: !target ? LABEL.podivat : choose ? "Vyberte tady" : LABEL[step.action] || LABEL.podivat,
                       dismiss: false,
                       side: target && step.action === FILL ? "nad" : "pod" });
      placeSoon();
      [450, 1100].forEach(function (delay) { window.setTimeout(keepInView, delay); });
      if (step.ready) {
        // pole dostalo (novou) hodnotu – vybraný klient, zvolený soubor → krok je splněný;
        // hodnota, která tu už byla (návrat tlačítkem Zpět), krok sama neodbaví
        var had = value(step.ready);
        poll = window.setInterval(function () {
          var now = value(step.ready);
          if (now && now !== had) {
            stopPoll();
            goTo(following);
          } else if (!now) had = "";
        }, 400);
      }
    }
    // Ukazované místo musí být v okně: prohlížeč po načtení sám posouvá na kotvu v adrese
    // a stránka se může ještě překreslit.
    function keepInView() {
      if (!marked || !document.contains(marked)) return;
      var rect = marked.getBoundingClientRect();
      var out = tall(marked) ? (rect.top > window.innerHeight - 80 || rect.bottom < 80)
                             : (rect.top < 0 || rect.bottom > window.innerHeight);
      if (out) marked.scrollIntoView({ block: tall(marked) ? "start" : "center", behavior: "auto" });
      placeSoon();
    }
    // Stránka se překreslila (HTMX): ukázaný prvek může být nový, nebo se posunul mimo okno
    // (po výběru klienta přibudou testy a tlačítko sjede dolů) – ukázat znovu.
    document.body.addEventListener("htmx:afterSettle", function (event) {
      if (content.contains(event.target) || !read(TOUR)) { placeSoon(); return; }
      if (marked && !document.contains(marked)) { renderTour(); return; }
      if (marked) {
        var rect = marked.getBoundingClientRect();
        if (rect.bottom > window.innerHeight || rect.top < 0) {
          marked.scrollIntoView({ block: tall(marked) ? "start" : "center", behavior: "smooth" });
        }
      }
      placeSoon();
    });

    // --- povely z hlasu: otevřít panel, přepnout záložku, spustit průvodce ---------
    function whenLoaded(callback) {
      if (content.querySelector(".asist-zalozky")) { callback(); return; }
      var once = function (event) {
        if (event.target !== content) return;
        document.body.removeEventListener("htmx:afterSwap", once);
        window.setTimeout(callback, 0);                 // až po přepnutí záložky výše
      };
      document.body.addEventListener("htmx:afterSwap", once);
      if (!loaded) load();
    }
    document.addEventListener("asist:povel", function (event) {
      var wanted = event.detail || {};
      if (wanted.kind === "panel") {
        if (wanted.open) open(); else close();
      } else if (wanted.kind === "tab") {
        open();
        whenLoaded(function () { tab(wanted.tab); if (wanted.done) wanted.done(); });
      } else if (wanted.kind === "tour") {
        whenLoaded(function () { startTour(wanted.key); });
      }
    });

    // --- obsluha panelu ------------------------------------------------------------
    root.addEventListener("click", function (event) {
      var target;
      if (event.target.closest("[data-asist-otevrit]")) open();
      else if (event.target.closest("[data-asist-zavrit]")) close();
      else if ((target = event.target.closest("[data-asist-zalozka]"))) tab(target.dataset.asistZalozka);
      else if ((target = event.target.closest("[data-asist-pruvodce]"))) startTour(target.dataset.asistPruvodce);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      if (!read(TOUR)) clearShow();                   // v průvodci šipka zůstává
      if (root.classList.contains("je-otevrena")) close();
    });

    // --- po načtení stránky --------------------------------------------------------
    if (read(TOUR)) {
      renderTour();
    } else {
      var pending = read(SHOW);
      if (pending && pending.path === window.location.pathname) {
        window.setTimeout(function () { showAt(pending.selector, { text: pending.text }); }, 250);
      }
    }
    save(SHOW, null);
    placeSoon();
    if (read(OPEN) && !read(TOUR) && !overlay()) open();
  });
})();
