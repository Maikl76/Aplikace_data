/*
 * Asistentka: panel (co teď · zeptat se · provedu vás), zvýraznění místa na stránce
 * a průvodce krok za krokem přes více stránek.
 *
 * Nic neodesílá kromě dotazu, který uživatel sám napíše (HTMX formulář v panelu).
 * Kroky právě otevřené stránky čte přímo ze stránky (značka {% steps %}) – zůstávají
 * v prohlížeči. Stav (otevřený panel, záložka, průvodce, co ukázat po načtení stránky)
 * je v sessionStorage, takže přežije přechod na jinou stránku a skončí se zavřením okna.
 */
(function () {
  "use strict";

  var OPEN = "asist-otevreno", TAB = "asist-zalozka", SHOW = "asist-ukaz", TOUR = "asist-pruvodce";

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
          var card = el("article", "asist-polozka");
          card.appendChild(el("h4", "", item.dataset.nazev +
            (item.dataset.volitelne === "1" ? " (volitelné)" : "")));
          card.appendChild(el("p", "asist-text", item.dataset.text));
          var button = el("button", "btn btn-sm btn-primary", "Ukázat na stránce");
          button.type = "button";
          button.addEventListener("click", function () {
            if (overlay()) close();
            showAt(item, section.dataset.asistPostup + ": " + item.dataset.nazev);
          });
          card.appendChild(button);
          list.appendChild(card);
        });
      });
      box.hidden = count === 0;
    }

    // --- zvýraznění místa ----------------------------------------------------------
    var marked = null, bubble = null;
    function clearShow() {
      if (marked) marked.classList.remove("asist-zde");
      if (bubble) bubble.remove();
      marked = bubble = null;
    }
    function find(selector) {
      if (!selector) return null;
      if (typeof selector !== "string") return selector;
      try { return document.querySelector(selector); } catch (e) { return null; }
    }
    function visible(node) {
      // prvek ve sbaleném <details> rozbalit; jinak neviditelný prvek ukázat nejde
      var details = node.closest("details:not([open])");
      while (details) { details.open = true; details = details.parentElement.closest("details:not([open])"); }
      return node.getClientRects().length > 0;
    }
    function tall(node) { return node.getBoundingClientRect().height > window.innerHeight * 0.55; }
    function placeBubble() {
      if (!marked || !bubble) return;
      var rect = marked.getBoundingClientRect();
      var page = document.documentElement;
      var inside = tall(marked);               // u velkého prvku (tabulka) bublina u jeho začátku
      var top = (inside ? rect.top + 12 : rect.bottom + 14) + window.scrollY;
      var above = !inside && top + bubble.offsetHeight + 16 > page.scrollHeight;
      if (above) top = rect.top + window.scrollY - bubble.offsetHeight - 14;
      var left = Math.max(8, Math.min(rect.left + window.scrollX + (inside ? 12 : 0),
                                      page.clientWidth - bubble.offsetWidth - 8));
      bubble.classList.toggle("je-nad", above);
      bubble.classList.toggle("je-uvnitr", inside);
      bubble.style.top = Math.max(8, top) + "px";
      bubble.style.left = left + "px";
    }
    function showAt(target, text, strict) {
      clearShow();
      // místo, které na stránce není: ukázat aspoň postup stránky – ne u nápovědy „kudy“
      var node = find(target) || (strict ? null : find("#pruvodce") || find("main h1"));
      if (!node || !visible(node)) return false;
      marked = node;
      node.classList.add("asist-zde");
      node.scrollIntoView({ block: tall(node) ? "start" : "center", behavior: "smooth" });
      if (text) {
        bubble = el("div", "asist-bublina");
        bubble.appendChild(el("strong", "", "Tady"));
        bubble.appendChild(el("span", "", text));
        var ok = el("button", "", "Rozumím");
        ok.type = "button";
        ok.addEventListener("click", clearShow);
        bubble.appendChild(el("br"));
        bubble.appendChild(ok);
        document.body.appendChild(bubble);
        placeBubble();
      }
      return true;
    }
    window.addEventListener("resize", placeBubble);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { clearShow(); if (root.classList.contains("je-otevrena")) close(); }
    });

    // odkaz „… a ukázat“: cílová stránka místo zvýrazní po načtení
    document.addEventListener("click", function (event) {
      var link = event.target.closest("a[data-asist-ukaz]");
      if (!link) return;
      var url = new URL(link.href, window.location.href);
      var data = { path: url.pathname, selector: link.dataset.asistUkaz || "",
                   text: link.dataset.asistText || "" };
      if (url.pathname === window.location.pathname && url.search === window.location.search) {
        event.preventDefault();                       // jsme na té stránce – ukázat hned
        if (overlay()) close();
        showAt(data.selector, data.text);
        return;
      }
      save(SHOW, data);
      if (overlay()) save(OPEN, null);                // ať panel na další stránce místo nezakryje
    });

    // --- průvodce krok za krokem ---------------------------------------------------
    var card = null, settle = null;
    var launcher = root.querySelector(".asist-tlacitko");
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
    // nad ni; kdyby karta zakryla zvýrazněné místo, přesune se nahoru.
    function placeCard() {
      var bar = stickyBar();
      if (launcher) launcher.style.bottom = bar ? above(bar) : "";
      if (!card) return;
      card.classList.remove("je-nahore");
      card.style.bottom = bar ? above(bar) : "";
      if (!marked) return;
      var a = card.getBoundingClientRect(), b = marked.getBoundingClientRect();
      if (overlaps(a, b) && b.top > a.height + 28) {
        card.style.bottom = "";
        card.classList.add("je-nahore");
      }
    }
    function placeCardSoon() {
      window.clearTimeout(settle);
      settle = window.setTimeout(placeCard, 140);          // až dojede plynulé posouvání
    }
    window.addEventListener("scroll", placeCardSoon, { passive: true });
    window.addEventListener("resize", placeCardSoon);
    function matches(step) {
      try { return new RegExp(step.path).test(window.location.pathname); } catch (e) { return false; }
    }
    function endTour() {
      save(TOUR, null);
      clearShow();
      if (card) card.remove();
      card = null;
    }
    function goTo(index) {
      var state = read(TOUR);
      if (!state) return;
      if (index >= state.steps.length) { endTour(); return; }
      state.index = Math.max(0, index);
      state.seen = -1;                  // krok zvolený tlačítkem: nepřeskakovat, i když je jinde
      save(TOUR, state);
      var step = state.steps[state.index];
      if (step.url && !matches(step)) { window.location.href = step.url; return; }
      renderTour();
    }
    function startTour(key) {
      var data = document.getElementById("asist-pruvodci-data");
      var tours = {};
      try { tours = JSON.parse(data.textContent); } catch (e) { return; }
      if (!tours[key]) return;
      save(TOUR, { key: key, title: tours[key].title, steps: tours[key].steps, index: 0 });
      close();
      goTo(0);
    }
    function renderTour() {
      var state = read(TOUR);
      if (card) card.remove();
      card = null;
      clearShow();
      if (!state || !state.steps || !state.steps.length) return;
      var step = state.steps[state.index];
      var next = state.steps[state.index + 1];
      // Krok už uživatel na jeho stránce viděl a sám přešel na stránku dalšího – průvodce
      // jde s ním. Krok, u kterého ještě nebyl, se nepřeskočí (den → zadávání → zpět den).
      if (!matches(step) && next && matches(next) && state.seen === state.index) {
        state.index += 1;
        step = next;
      }
      var here = matches(step), last = state.index === state.steps.length - 1;
      if (here) state.seen = state.index;
      save(TOUR, state);
      card = el("div", "asist-krok no-print");
      card.setAttribute("role", "dialog");
      card.setAttribute("aria-label", "Průvodce: " + state.title);
      var head = el("div", "asist-krok-hlava");
      head.appendChild(el("strong", "", "Asistentka provádí"));
      head.appendChild(el("span", "", state.title + " · krok " + (state.index + 1) + " z " +
                                      state.steps.length));
      card.appendChild(head);
      card.appendChild(el("h4", "", step.title));
      card.appendChild(el("p", "", step.text));
      // krok je na záznamu, který si uživatel otevírá sám: z téhle stránky se k němu jde tudy
      var via = null;
      if (!here && step.via) {
        try { if (new RegExp(step.via.path).test(window.location.pathname)) via = step.via; } catch (e) { via = null; }
      }
      if (!here) {
        card.appendChild(el("p", "asist-krok-kde", via ? via.text : step.url
          ? "Tenhle krok je na jiné stránce."
          : "Otevřete si záznam, kterého se krok týká – průvodce na něj přejde sám."));
      }
      var buttons = el("div", "asist-krok-tlacitka");
      function button(label, cls, action) {
        var b = el("button", cls, label);
        b.type = "button";
        b.addEventListener("click", action);
        buttons.appendChild(b);
      }
      if (state.index > 0) button("Zpět", "btn btn-sm", function () { goTo(state.index - 1); });
      if (!here && step.url) {
        button("Otevřít stránku", "btn btn-sm btn-primary", function () { window.location.href = step.url; });
      }
      button(last ? "Hotovo" : "Další", "btn btn-sm" + (here || !step.url ? " btn-primary" : ""),
             function () { goTo(state.index + 1); });
      button("Ukončit průvodce", "asist-konec", endTour);
      card.appendChild(buttons);
      document.body.appendChild(card);
      if (here) showAt(step.target, "");
      else if (via) showAt(via.target, "", true);
      placeCardSoon();
    }

    // --- obsluha panelu ------------------------------------------------------------
    root.addEventListener("click", function (event) {
      var target;
      if (event.target.closest("[data-asist-otevrit]")) open();
      else if (event.target.closest("[data-asist-zavrit]")) close();
      else if ((target = event.target.closest("[data-asist-zalozka]"))) tab(target.dataset.asistZalozka);
      else if ((target = event.target.closest("[data-asist-pruvodce]"))) startTour(target.dataset.asistPruvodce);
    });

    // --- po načtení stránky --------------------------------------------------------
    if (read(TOUR)) {
      renderTour();
    } else {
      var pending = read(SHOW);
      if (pending && pending.path === window.location.pathname) {
        window.setTimeout(function () { showAt(pending.selector, pending.text); }, 250);
      }
    }
    save(SHOW, null);
    placeCardSoon();
    if (read(OPEN) && !read(TOUR) && !overlay()) open();
  });
})();
