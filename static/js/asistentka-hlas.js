/*
 * Asistentka – hlas: stálý poslech, povely průvodce, nadiktovaná otázka a čtení nahlas.
 *
 * Načítá se jen tam, kde je hlas zapnutý v nastavení (VOICE_STT). Dva způsoby poslechu:
 *   local   – mikrofon → úsek řeči (pozná ho tenhle skript podle hlasitosti) → WAV 16 kHz
 *             → aplikace ho přepíše v počítači laboratoře a vrátí, co s tím;
 *   browser – řeč rozpoznává prohlížeč (zkušební provoz), aplikace dostane jen text.
 * Co s řečeným udělat, rozhoduje vždy aplikace (apps/assistant/voice.py): reaguje se jen na
 * oslovení „Asistentko, …“ a v průvodci na samostatné „další“, „zpět“, „přeskočit“, „ukončit“.
 * Ostatní řeč aplikace zahodí a sem se nevrátí.
 *
 * Hlas nic nemění: povel jen zmáčkne tlačítko, které na kartě průvodce je. Mikrofon je
 * zapnutý, jen dokud je hlas zapnutý (ukazatel u tlačítka asistentky), a nahrávka se neukládá.
 * Zapnutí si pamatuje okno prohlížeče (sessionStorage), takže průvodce přes víc stránek
 * poslouchá dál; po 20 minutách bez oslovení se hlas vypne sám. Neposlouchá se při čtení
 * nahlas (asistentka by slyšela sama sebe) a na schované stránce (jiná záložka, zakryté okno).
 */
(function () {
  "use strict";

  var STATE = "asist-hlas";
  var RATE = 16000;
  var IDLE_OFF = 20 * 60 * 1000;      // bez oslovení se hlas sám vypne
  var ADDRESSED = 8000;               // po samotném „Asistentko“ patří další věta jí
  var CONFIRM = 20;                   // s – tak dlouho čeká nadiktovaná otázka na „ano“ / „zrušit“
  var MAX_UTTERANCE = 15;             // s – delší úsek se ukončí
  var END_SILENCE = 0.8;              // s ticha = konec věty
  var MIN_SPEECH = 0.25;              // s – kratší zvuk (lupnutí, kašel) se neposílá
  var CALIBRATE = 0.5;                // s po zapnutí mikrofonu se jen měří hluk místnosti

  function load() {
    try { return JSON.parse(sessionStorage.getItem(STATE)) || {}; } catch (e) { return {}; }
  }
  function store(state) {
    try { sessionStorage.setItem(STATE, JSON.stringify(state)); } catch (e) { /* bez úložiště */ }
  }

  document.addEventListener("DOMContentLoaded", function () {
    var root = document.getElementById("asistentka");
    if (!root || !root.dataset.hlasPrepis) return;
    var cfg = {
      stt: root.dataset.hlasPrepis, tts: root.dataset.hlasCteni, url: root.dataset.hlasUrl,
      speakUrl: root.dataset.hlasCteniUrl, statusUrl: root.dataset.hlasStavUrl,
      worklet: root.dataset.hlasMikrofon
    };
    var toggle = root.querySelector("[data-asist-hlas-prepnout]");
    var toggleLabel = root.querySelector("[data-asist-hlas-napis]");
    var readBox = root.querySelector("[data-asist-hlas-cteni]");
    var statusLine = root.querySelector("[data-asist-hlas-stav]");
    var consent = root.querySelector("[data-asist-hlas-souhlas]");
    var ear = root.querySelector("[data-asist-ucho]");
    var earText = root.querySelector("[data-asist-ucho-text]");
    if (!toggle || !ear) return;

    var state = load();
    if (state.read === undefined) state.read = true;
    var muted = false;                // při čtení nahlas se neposlouchá (slyšela by sama sebe)
    var addressedUntil = 0;
    var question = null;              // nadiktovaná otázka, která čeká na odeslání

    // --- stav na obrazovce ---------------------------------------------------------
    var bubble = null, bubbleTimer = 0;
    // zpráva v panelu a krátce i u ukazatele poslechu (panel bývá při průvodci zavřený)
    function status(text, quiet) {
      if (statusLine) statusLine.textContent = text || "";
      if (quiet || !text) return;
      if (!bubble) {
        bubble = document.createElement("div");
        bubble.className = "asist-ucho-bublina no-print";
        bubble.setAttribute("role", "status");
        root.appendChild(bubble);
      }
      bubble.textContent = text;
      bubble.hidden = false;
      window.clearTimeout(bubbleTimer);
      bubbleTimer = window.setTimeout(function () { bubble.hidden = true; }, Math.min(12000, 3500 + text.length * 60));
    }
    function earState(text, cls) {
      ear.classList.remove("je-rec", "je-prace", "je-cteni");
      if (cls) ear.classList.add(cls);
      earText.textContent = text;
    }
    function listening() { if (state.on) earState("Poslouchám", ""); }
    function render() {
      toggle.setAttribute("aria-pressed", state.on ? "true" : "false");
      toggle.classList.toggle("btn-primary", !!state.on);
      toggleLabel.textContent = state.on ? "Vypnout hlas" : "Zapnout hlas";
      ear.hidden = !state.on;
      document.documentElement.classList.toggle("asist-hlas-zapnut", !!state.on);
      if (readBox) readBox.checked = !!state.read;
      hint();
    }
    // na kartě průvodce připomenout, co jde říct
    function hint() {
      var card = document.querySelector(".asist-krok");
      if (!card) return;
      var line = card.querySelector(".asist-krok-hlas");
      if (!state.on) { if (line) line.remove(); return; }
      if (!line) {
        line = document.createElement("p");
        line.className = "asist-krok-hlas";
        line.textContent = "Hlasem: „další“ · „zpět“ · „přeskočit“ · „ukončit“ · „Asistentko, zopakuj“";
        card.insertBefore(line, card.querySelector(".asist-krok-tlacitka"));
      }
    }
    function csrf() {
      try { return JSON.parse(document.body.getAttribute("hx-headers"))["X-CSRFToken"]; } catch (e) { return ""; }
    }
    function order(detail) { document.dispatchEvent(new CustomEvent("asist:povel", { detail: detail })); }

    // --- co s tím, co bylo řečeno ---------------------------------------------------
    // „addressed“ = věta začala v době, kdy asistentka po oslovení čekala (otázka trvá
    // pár sekund – rozhoduje, kdy ji člověk začal říkat, ne kdy domluvil)
    function situation(addressed) {
      var form = new FormData();
      var card = document.querySelector(".asist-krok");
      var labels = card ? Array.prototype.map.call(card.querySelectorAll("button"), function (b) {
        return b.textContent.trim();
      }) : [];
      form.append("pruvodce", card ? "1" : "0");
      form.append("tlacitka", JSON.stringify(labels));
      form.append("osloveno", addressed || Date.now() < addressedUntil ? "1" : "0");
      form.append("ceka", question ? "1" : "0");
      return form;
    }
    var busy = false, waiting = null;
    function send(form) {
      if (busy) { waiting = form; return; }             // čeká jen poslední věta
      busy = true;
      if (state.on && !muted) earState("Přepisuji…", "je-prace");
      window.fetch(cfg.url, { method: "POST", body: form, credentials: "same-origin",
                              headers: { "X-CSRFToken": csrf() } })
        .then(function (response) {
          if ((response.headers.get("Content-Type") || "").indexOf("json") < 0) {
            // místo odpovědi přišla stránka: přihlášení (účet je odhlášený) nebo chyba aplikace
            return { status: 0, data: { chyba: response.redirected || response.status === 403
              ? "Hlas se vypnul – obnovte stránku a případně se znovu přihlaste."
              : "Hlas teď nejde (chyba " + response.status + ")." } };
          }
          return response.json().then(function (data) { return { status: response.status, data: data }; });
        })
        .then(function (result) {
          if (result.status === 200) act(result.data);
          else if (result.status !== 400) stop((result.data && result.data.chyba) || "Hlas teď nejde.");
        }, function () { status("Spojení s aplikací se nepovedlo – zkuste to říct znovu."); })
        .catch(function (error) {                       // chyba při provádění povelu poslech nezastaví
          if (window.console) window.console.error(error);
        })
        .then(function () {
          busy = false;
          if (!muted && Date.now() >= addressedUntil) listening();
          if (waiting && state.on) { var next = waiting; waiting = null; send(next); }
        });
    }
    function press(label) {
      var buttons = document.querySelectorAll(".asist-krok button");
      for (var i = 0; i < buttons.length; i++) {
        if (buttons[i].textContent.trim() === label) { buttons[i].click(); return true; }
      }
      return false;
    }
    function act(result) {
      if (!result || !result.kind || result.kind === "none") return;
      state.last = Date.now();
      store(state);
      addressedUntil = 0;
      if (result.heard) status("Slyšela jsem: „" + result.heard + "“");
      switch (result.kind) {
        case "button": press(result.label); break;
        case "repeat": if (lastStep) say(lastStep.text, true); break;
        case "say": say(result.text, true); break;
        case "listen":
          addressedUntil = Date.now() + ADDRESSED;
          earState("Ano? Poslouchám…", "je-rec");
          window.setTimeout(function () { if (!muted && Date.now() >= addressedUntil) listening(); }, ADDRESSED + 50);
          break;
        case "tab": order({ kind: "tab", tab: result.tab }); break;
        case "panel": order({ kind: "panel", open: result.open }); break;
        case "tour": order({ kind: "tour", key: result.key }); break;
        case "voice": if (!result.on) stop("Hlas je vypnutý."); break;
        case "reading":
          state.read = !!result.on;
          store(state);
          render();
          if (!state.read) silence(); else say("Budu číst nahlas.", true);
          break;
        case "question": ask(result.text); break;
        case "confirm": if (question) submitQuestion(); break;
        case "cancel": if (question) cancelQuestion("Otázku jsem zahodila."); break;
      }
    }

    // --- nadiktovaná otázka: ukázat a počkat na „ano“ ---------------------------------
    // Rozhodnuto 12/2026: otázka z hlasu se sama neodesílá – až po „ano“ nebo tlačítkem.
    // (Kdyby asistentka vzala za otázku cizí větu, nesmí se bez potvrzení uložit.)
    var note = null;                  // řádek pod polem otázky
    function dropNote() { if (note) { note.remove(); note = null; } }
    // S větou: otázku zahodit a říct proč. Bez ní: jen přestat čekat, text v poli zůstává.
    function cancelQuestion(message) {
      if (question) {
        window.clearTimeout(question.timer);
        if (message) { question.field.value = ""; status(message); }
        question = null;
      }
      dropNote();
    }
    function submitQuestion() {
      var form = question.form;
      cancelQuestion("");
      expecting = true;
      if (form.requestSubmit) form.requestSubmit();
      else if (window.htmx) window.htmx.trigger(form, "submit");
    }
    function ask(text) {
      cancelQuestion("");
      order({ kind: "tab", tab: "dotaz", done: function () {
        var form = document.querySelector("#asist-obsah form.asist-formular");
        var field = form && form.querySelector("textarea[name=otazka]");
        if (!field) return;
        field.value = text;
        note = document.createElement("p");
        note.className = "asist-ceka";
        note.setAttribute("role", "status");
        note.textContent = "Mám ji odeslat? Řekněte „ano“, nebo „zrušit“. Text jde i upravit a odeslat tlačítkem.";
        field.parentNode.parentNode.insertBefore(note, field.parentNode.nextSibling);
        var mine = question = { form: form, field: field, timer: 0 };
        // „Ano“ zazní v laboratoři i jinak, proto se na něj čeká jen chvíli. Potom otázka
        // zůstane v poli a odeslat ji jde už jen tlačítkem (nebo ji říct znovu).
        mine.timer = window.setTimeout(function () {
          if (question !== mine) return;
          question = null;
          if (note) note.textContent = "Otázka zůstala v poli – odešlete ji tlačítkem Zeptat se, nebo ji řekněte znovu.";
        }, CONFIRM * 1000);
        // kdo do pole sáhne, odesílá si sám
        field.addEventListener("input", function () { cancelQuestion(""); }, { once: true });
        say("Mám otázku odeslat? Řekněte ano, nebo zrušit.", true);
      } });
    }

    // --- čtení nahlas ---------------------------------------------------------------
    var player = null, speaking = 0, blocked = "", read = {}, expecting = false;
    var lastStep = root.asistKrok && root.asistKrok.text ? root.asistKrok : null;   // krok už na stránce
    var saidStep = "";                // krok průvodce, který se na téhle stránce už četl
    var muteLimit = 0, unmuteTimer = 0;
    // při čtení se neposlouchá; „limit“ je pojistka, kdyby prohlížeč konec čtení neohlásil
    function mute(limit) {
      window.clearTimeout(unmuteTimer);            // konec předchozího čtení už poslech pustit nesmí
      muted = true;
      reset();
      if (recognition) { try { recognition.abort(); } catch (e) { /* neběží */ } }
      earState("Čtu nahlas…", "je-cteni");
      window.clearTimeout(muteLimit);
      muteLimit = window.setTimeout(function () { if (muted) silence(); }, limit);
    }
    function unmute() {
      window.clearTimeout(muteLimit);
      window.clearTimeout(unmuteTimer);
      unmuteTimer = window.setTimeout(function () {             // dozvuk z reproduktorů
        muted = false;
        listening();
        if (cfg.stt === "browser" && state.on && !document.hidden) hear();
      }, 350);
    }
    function silence() {
      speaking += 1;
      if (player) { player.pause(); player = null; }
      if (window.speechSynthesis) window.speechSynthesis.cancel();
      if (muted) unmute();
    }
    // přečte text (když je čtení zapnuté); „always“ = i krátká odpověď na povel.
    // Vrací, jestli se čtení opravdu pustilo.
    function say(text, always) {
      if (!text) return false;
      if (always) status(text);
      if (!state.on || !state.read || cfg.tts === "off") return false;
      silence();
      var mine = speaking;
      var limit = Math.min(90000, 5000 + text.length * 130);       // nejdéle tak dlouho může čtení trvat
      if (cfg.tts === "piper") {
        var form = new FormData();
        form.append("text", text);
        window.fetch(cfg.speakUrl, { method: "POST", body: form, credentials: "same-origin",
                                     headers: { "X-CSRFToken": csrf() } })
          .then(function (response) { return response.ok ? response.blob() : Promise.reject(response); })
          .then(function (blob) {
            if (mine !== speaking || !state.on) return null;
            var url = URL.createObjectURL(blob);
            player = new Audio(url);
            var done = function () { URL.revokeObjectURL(url); if (mine === speaking) { player = null; unmute(); } };
            player.onended = done;
            player.onerror = done;
            mute(limit);
            return player.play().catch(function () {
              // prohlížeč po načtení stránky nedovolí hrát zvuk, dokud na ni uživatel neklikne
              blocked = text;
              done();
            });
          })
          .catch(function () { /* hlas neodpověděl – text je na obrazovce */ });
      } else if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
        czechVoice(function (voice) {
          if (mine !== speaking || !state.on) return;
          if (!voice) {
            // cizí hlas by česká slova komolil – raději nečíst
            if (!noVoice) status("Tento prohlížeč nemá český hlas – čtení nahlas zůstává vypnuté, text je na obrazovce.", true);
            noVoice = true;
            return;
          }
          var utterance = new SpeechSynthesisUtterance(text);
          utterance.lang = voice.lang;
          utterance.voice = voice;
          utterance.onstart = function () { if (mine === speaking) mute(limit); };
          utterance.onend = utterance.onerror = function () { if (mine === speaking) unmute(); };
          window.speechSynthesis.speak(utterance);
        });
      }
      return true;
    }
    // krok průvodce se na stránce čte jednou (znovu jen na „zopakuj“ nebo po novém zapnutí hlasu)
    function sayStep(step) {
      if (saidStep !== step.text && say(step.text)) saidStep = step.text;
    }
    // český hlas prohlížeče (seznam hlasů se načítá se zpožděním)
    var noVoice = false;
    function czechVoice(callback) {
      var synth = window.speechSynthesis;
      function pick() {
        var found = synth.getVoices().filter(function (v) { return /^cs/i.test(v.lang); });
        return found.filter(function (v) { return v.localService; })[0] || found[0] || null;
      }
      if (synth.getVoices().length) { callback(pick()); return; }
      var done = false;
      function finish() { if (!done) { done = true; callback(pick()); } }
      synth.addEventListener("voiceschanged", finish, { once: true });
      window.setTimeout(finish, 1200);
    }
    ["pointerdown", "keydown"].forEach(function (name) {
      document.addEventListener(name, function () {
        if (audio && audio.context.state === "suspended") audio.context.resume().catch(function () {});
        if (blocked) { var text = blocked; blocked = ""; say(text); }
      }, true);
    });
    // krok průvodce: přečíst a připomenout, co jde říct
    document.addEventListener("asist:krok", function (event) {
      var step = event.detail || {};
      hint();
      if (!step.text) { lastStep = null; saidStep = ""; return; }          // průvodce skončil
      var same = lastStep && lastStep.key === step.key && lastStep.text === step.text;
      lastStep = step;
      if (!same) sayStep(step);
    });
    // odpověď na otázku položenou teď: přečíst (starší odpovědi v panelu ne)
    function answers() {
      var cards = document.querySelectorAll('#asist-obsah article[id^="asist-dotaz-"]');
      for (var i = 0; i < cards.length; i++) {
        var card = cards[i];
        if (read[card.id] || card.querySelector(".asist-pise")) continue;
        read[card.id] = true;
        if (!expecting) continue;
        expecting = false;
        var answer = card.querySelector(".asist-odpoved");
        var passages = card.querySelectorAll(".asist-pasaz").length;
        say(answer ? answer.textContent : passages
          ? "K tomu jsem v nápovědě našla pasáže – máte je na obrazovce."
          : "K tomuhle jsem nic nenašla.");
      }
    }
    var content = document.getElementById("asist-obsah");
    if (content && window.MutationObserver) {
      new MutationObserver(answers).observe(content, { childList: true, subtree: true });
    }
    document.body.addEventListener("htmx:beforeRequest", function (event) {
      if (event.target && event.target.matches && event.target.matches("form.asist-formular")) {
        cancelQuestion("");                          // odesláno (hlasem i tlačítkem) – už nic nečeká
        answers();                                   // co v panelu už je, se číst nebude
        expecting = true;
      }
    });

    // --- poslech: mikrofon a rozpoznání, kdy někdo mluví (režim local) --------------
    var audio = null;
    var vad = { noise: 0.004, calm: [], calibrated: false, speech: false, voiced: 0, quiet: 0, loud: 0,
                levels: [], addressed: false, blocks: [], pre: [] };
    function reset() {
      vad.speech = false;
      vad.voiced = vad.quiet = vad.loud = 0;
      vad.levels = [];
      vad.addressed = false;
      vad.blocks = [];
      vad.pre = [];
    }
    function onBlock(block, rate) {
      // při čtení nahlas a na schované stránce (jiná záložka, zakryté okno) se neposlouchá
      if (muted || !state.on || document.hidden) { if (vad.speech || vad.pre.length) reset(); return; }
      var sum = 0;
      for (var i = 0; i < block.length; i++) sum += block[i] * block[i];
      var level = Math.sqrt(sum / block.length);
      var seconds = block.length / rate;                       // délka bloku
      if (!vad.calibrated) {
        // Nejdřív hluk místnosti: bez toho by se stálý zvuk (trenažér, rádio) vzal za řeč a
        // první povel po zapnutí nebo po načtení stránky by čekal, až patnáctivteřinový úsek skončí.
        vad.calm.push(level);
        if (vad.calm.length * seconds >= CALIBRATE) {
          vad.noise = Math.min(0.05, Math.max(vad.noise, background(vad.calm)));
          vad.calibrated = true;
          vad.calm = [];
        }
        return;
      }
      var threshold = Math.max(0.01, vad.noise * 3);
      if (!vad.speech) {
        vad.pre.push(block);
        if (vad.pre.length * seconds > 0.4) vad.pre.shift();   // kousek před začátkem řeči
        if (level > threshold) {
          vad.voiced += 1;
          if (vad.voiced * seconds >= 0.08) {
            vad.speech = true;
            vad.blocks = vad.pre.slice();
            vad.pre = [];
            vad.quiet = 0;
            vad.loud = vad.voiced;
            vad.addressed = Date.now() < addressedUntil;
            earState("Slyším…", "je-rec");
          }
        } else {
          vad.voiced = 0;
          vad.noise = Math.min(0.05, vad.noise * 0.97 + level * 0.03);   // klidová hladina místnosti
        }
        return;
      }
      vad.blocks.push(block);
      vad.levels.push(level);
      if (level > threshold * 0.6) { vad.quiet = 0; vad.loud += 1; } else vad.quiet += 1;
      var tooLong = vad.blocks.length * seconds >= MAX_UTTERANCE;
      if (vad.quiet * seconds >= END_SILENCE || tooLong) {
        var blocks = vad.blocks, loud = vad.loud * seconds, addressed = vad.addressed;
        // Úsek, který neskončil tichem, ale délkou, znamená stálý zvuk v místnosti (trenažér,
        // větrák, rádio). Jeho tišší místa se berou jako nová klidová hladina – jinak by poslech
        // posílal k přepisu jeden patnáctivteřinový úsek hluku za druhým.
        if (tooLong) vad.noise = Math.min(0.05, Math.max(vad.noise, background(vad.levels)));
        reset();
        listening();
        if (loud < MIN_SPEECH) return;
        var form = situation(addressed);
        form.append("zvuk", wav(blocks, rate), "rec.wav");
        send(form);
      }
    }
    // hladina, pod kterou je úsek tišší jen ve třetině času (krátká odmlka ji nesníží)
    function background(levels) {
      var sorted = levels.slice().sort(function (a, b) { return a - b; });
      return sorted.length ? sorted[Math.floor(sorted.length * 0.3)] : 0;
    }
    // bloky z mikrofonu → WAV 16 kHz, mono, 16 bitů
    function wav(blocks, rate) {
      var total = 0, offset = 0, i;
      for (i = 0; i < blocks.length; i++) total += blocks[i].length;
      var all = new Float32Array(total);
      for (i = 0; i < blocks.length; i++) { all.set(blocks[i], offset); offset += blocks[i].length; }
      var ratio = Math.max(1, rate / RATE);
      var length = Math.floor(total / ratio);
      var buffer = new ArrayBuffer(44 + length * 2), view = new DataView(buffer);
      function text(at, value) { for (var k = 0; k < value.length; k++) view.setUint8(at + k, value.charCodeAt(k)); }
      text(0, "RIFF"); view.setUint32(4, 36 + length * 2, true); text(8, "WAVE");
      text(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
      view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true); view.setUint16(32, 2, true);
      view.setUint16(34, 16, true); text(36, "data"); view.setUint32(40, length * 2, true);
      for (i = 0; i < length; i++) {
        var from = Math.floor(i * ratio), to = Math.min(total, Math.floor((i + 1) * ratio)), sum = 0;
        for (var j = from; j < to; j++) sum += all[j];               // průměr = jednoduchá dolní propust
        var sample = Math.max(-1, Math.min(1, sum / Math.max(1, to - from)));
        view.setInt16(44 + i * 2, sample < 0 ? sample * 32768 : sample * 32767, true);
      }
      return new Blob([buffer], { type: "audio/wav" });
    }
    function capture() {
      return navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }
      }).then(function (stream) {
        var context = null;
        function fail(error) {                                  // mikrofon nenechávat zapnutý
          stream.getTracks().forEach(function (track) { track.stop(); });
          if (context) context.close().catch(function () {});
          throw error;
        }
        try {
          var Context = window.AudioContext || window.webkitAudioContext;
          context = new Context();
          return context.audioWorklet.addModule(cfg.worklet).then(function () {
            var source = context.createMediaStreamSource(stream);
            var node = new AudioWorkletNode(context, "asist-mikrofon");
            var quiet = context.createGain();
            quiet.gain.value = 0;                               // do reproduktorů nic
            node.port.onmessage = function (event) { onBlock(event.data, context.sampleRate); };
            source.connect(node);
            node.connect(quiet);
            quiet.connect(context.destination);
            audio = { stream: stream, context: context };
            if (context.state === "suspended") context.resume().catch(function () {});
          }).catch(fail);
        } catch (error) {
          return fail(error);
        }
      });
    }
    // modely se načítají při prvním zapnutí; první věta by jinak čekala
    function warm() {
      return window.fetch(cfg.statusUrl, { credentials: "same-origin" })
        .then(function (response) { return response.json(); })
        .catch(function () { throw new Error("Spojení s aplikací se nepovedlo – zkuste hlas zapnout znovu."); })
        .then(function (info) {
          if (info.problem) throw new Error(info.problem);
          if (info.nacitam) {
            status("Připravuji rozpoznávání řeči – chvilku to trvá…");
            return new Promise(function (resolve) { window.setTimeout(resolve, 1500); }).then(warm);
          }
          return info;
        });
    }

    // --- poslech: rozpoznávání prohlížeče (režim browser) ---------------------------
    var recognition = null, failures = 0, spokeAddressed = false;
    function hear() {
      var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Recognition) return Promise.reject(new Error("Tento prohlížeč řeč rozpoznávat neumí – použijte Chrome nebo Edge."));
      if (document.hidden) return Promise.resolve();      // schovaná stránka: pustí se, až bude vidět
      if (!recognition) {
        recognition = new Recognition();
        recognition.lang = "cs-CZ";
        recognition.continuous = true;
        recognition.interimResults = false;
        recognition.onspeechstart = function () { spokeAddressed = Date.now() < addressedUntil; };
        recognition.onresult = function (event) {
          failures = 0;
          for (var i = event.resultIndex; i < event.results.length; i++) {
            if (!event.results[i].isFinal || muted || document.hidden) continue;
            var form = situation(spokeAddressed);
            spokeAddressed = false;
            form.append("text", event.results[i][0].transcript);
            send(form);
          }
        };
        recognition.onerror = function (event) {
          if (event.error === "not-allowed" || event.error === "service-not-allowed") {
            stop("Prohlížeč nemá povolený mikrofon. Povolte ho u adresy stránky a hlas zapněte znovu.");
          } else if (event.error !== "no-speech" && event.error !== "aborted") {
            // služba prohlížeče neodpovídá (bez internetu, bez mikrofonu…) – nezkoušet donekonečna
            failures += 1;
            if (failures >= 3) {
              stop("Rozpoznávání řeči v prohlížeči se nedaří spustit (" + event.error + "). " +
                   "Zkuste Chrome nebo Edge a připojení k internetu.");
            }
          }
        };
        // prohlížeč poslech po chvíli ticha ukončí – pustit ho znovu
        recognition.onend = function () {
          if (state.on && !muted && !document.hidden) {
            window.setTimeout(function () { if (state.on && !muted && !document.hidden) hear(); }, 300);
          }
        };
      }
      try { recognition.start(); } catch (e) { /* už běží */ }
      return Promise.resolve();
    }

    // --- zapnout a vypnout ----------------------------------------------------------
    function teardown() {
      silence();
      cancelQuestion("");
      reset();
      vad.calibrated = false;                 // po novém zapnutí se hluk místnosti změří znovu
      vad.calm = [];
      vad.noise = 0.004;
      if (audio) {
        audio.stream.getTracks().forEach(function (track) { track.stop(); });
        audio.context.close().catch(function () {});
        audio = null;
      }
      if (recognition) { try { recognition.abort(); } catch (e) { /* neběží */ } }
    }
    function stop(message) {
      state.on = false;
      saidStep = "";
      store(state);
      teardown();
      render();
      status(message || "Hlas je vypnutý.");
    }
    var starting = false;
    function start() {
      if (starting) return;
      if (!window.isSecureContext || (cfg.stt === "local" && !navigator.mediaDevices)) {
        stop("Mikrofon jde zapnout jen na počítači, kde aplikace běží (adresa localhost), " +
             "nebo přes zabezpečené připojení (https).");
        return;
      }
      state.on = true;
      state.agreed = true;
      state.last = Date.now();
      store(state);
      render();
      earState("Zapínám…", "je-prace");
      starting = true;
      var begin = cfg.stt === "local" ? capture().then(warm) : hear();
      begin.then(function () {
        starting = false;
        if (!state.on) { teardown(); return; }
        listening();
        status("Poslouchám. Oslovte mě „Asistentko, …“ – třeba „Asistentko, co teď?“", true);
        if (lastStep) sayStep(lastStep);           // krok, který je už na stránce a ještě se nečetl
      }).catch(function (error) {
        starting = false;
        var name = (error && error.name) || "";
        var reasons = {
          NotAllowedError: "Prohlížeč nemá povolený mikrofon. Povolte ho u adresy stránky a hlas zapněte znovu.",
          SecurityError: "Prohlížeč nemá povolený mikrofon. Povolte ho u adresy stránky a hlas zapněte znovu.",
          NotFoundError: "Počítač nemá mikrofon, nebo je vypnutý.",
          OverconstrainedError: "Počítač nemá mikrofon, nebo je vypnutý.",
          NotReadableError: "Mikrofon teď používá jiný program."
        };
        // vlastní hlášky (co chybí na serveru) jsou česky; hlášky prohlížeče se neukazují syrové
        stop(reasons[name] || (name === "Error" && error.message) ||
             "Mikrofon se nepodařilo zapnout" + (name ? " (" + name + ")." : "."));
      });
    }
    toggle.addEventListener("click", function () {
      if (state.on) { stop(); return; }
      if (state.agreed) { start(); return; }
      consent.hidden = false;
    });
    root.querySelector("[data-asist-hlas-ano]").addEventListener("click", function () {
      consent.hidden = true;
      start();
    });
    root.querySelector("[data-asist-hlas-ne]").addEventListener("click", function () { consent.hidden = true; });
    ear.addEventListener("click", function () { stop(); });
    // schovaná stránka neposlouchá; po návratu poslech pokračuje
    document.addEventListener("visibilitychange", function () {
      if (!state.on) return;
      if (document.hidden) {
        reset();
        if (recognition) { try { recognition.abort(); } catch (e) { /* neběží */ } }
      } else if (cfg.stt === "browser" && !muted && !starting) {
        hear();
      }
    });
    if (readBox) {
      readBox.addEventListener("change", function () {
        state.read = readBox.checked;
        store(state);
        if (!state.read) silence();
      });
    }
    window.setInterval(function () {
      if (state.on && Date.now() - (state.last || 0) > IDLE_OFF) {
        stop("Hlas se po 20 minutách bez oslovení sám vypnul.");
      }
    }, 30000);

    render();
    if (state.on) {
      if (Date.now() - (state.last || 0) > IDLE_OFF) stop("Hlas se po 20 minutách bez oslovení sám vypnul.");
      else start();
    }
  });
})();
