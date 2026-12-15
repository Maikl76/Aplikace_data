/*
 * Odečet normy z grafu (Články → článek → Normy z článku → Odečíst z grafu).
 *
 * Obrázek grafu se vloží do stránky (Ctrl+V nebo výběr souboru) – nikam se neukládá.
 * Dva kliky na svislou osu s napsanými hodnotami určí měřítko; klik na průměr skupiny
 * (vrchol sloupce, značka) a na konec chybové úsečky dá průměr a SD. Čísla se počítají
 * v souřadnicích obrázku (nezávisle na tom, jak velký je na obrazovce) a do formuláře
 * jdou jako JSON: skupiny a kalibrace osy (pro dohledání, jak hodnota vznikla).
 * Když server formulář vrátí s chybou, odečtené skupiny zůstanou (bez obrázku) –
 * stačí opravit a odeslat znovu.
 */
(function () {
  "use strict";
  const root = document.querySelector("[data-odecet]");
  if (!root) return;

  const frame = root.querySelector("[data-platno]");
  const canvas = frame.querySelector("canvas");
  const ctx = canvas.getContext("2d");
  const fileInput = root.querySelector("[data-obrazek]");
  const hint = root.querySelector("[data-pokyn]");
  const axisInputs = [root.querySelector("[name=osa1]"), root.querySelector("[name=osa2]")];
  const list = root.querySelector("[data-skupiny]");
  const template = root.querySelector("[data-skupina-vzor]");
  const bodyField = root.querySelector("[name=body]");
  const calibrationField = root.querySelector("[name=kalibrace]");
  const resetAxis = root.querySelector("[data-znovu-osa]");

  let image = null;
  let axis = [];            // [{y}] – dvě místa na ose (souřadnice obrázku)
  let groups = [];          // [{x, yMean, ySd, row, mean, sd, fixed}]
  let state = "obrazek";    // obrazek | osa | prumer | sd

  const TEXTS = {
    obrazek: "Vložte obrázek grafu: Ctrl+V (snímek obrazovky), nebo vyberte soubor.",
    osa: "Klikněte na svislé ose na dvě místa, jejichž hodnoty znáte (např. 0 a 50), a napište jejich hodnoty do polí v kroku 2.",
    prumer: "Klikněte na průměr skupiny – vrchol sloupce nebo značku.",
    sd: "Klikněte na konec chybové úsečky téže skupiny (průměr + SD).",
    obnoveno: "Odečtené skupiny zůstaly. Opravte, co aplikace hlásí, a dejte Navrhnout normy. "
      + "Nový obrázek grafu začne odečet znovu.",
  };

  function number(text) {
    const value = parseFloat(String(text || "").replace(",", ".").trim());
    return Number.isFinite(value) ? value : null;
  }

  function valueAt(y) {
    const v1 = number(axisInputs[0].value), v2 = number(axisInputs[1].value);
    if (axis.length < 2 || v1 === null || v2 === null || axis[0].y === axis[1].y) return null;
    return v1 + (y - axis[0].y) * (v2 - v1) / (axis[1].y - axis[0].y);
  }

  function fmt(value) {
    if (value === null || value === undefined) return "–";
    return (Math.round(value * 100) / 100).toString().replace(".", ",");
  }

  function setState(next) {
    state = next;
    hint.textContent = TEXTS[state];
    root.dataset.stav = state;
  }

  function draw() {
    if (!image) return;
    ctx.drawImage(image, 0, 0);
    const size = Math.max(4, Math.round(image.naturalWidth / 160));
    ctx.lineWidth = Math.max(2, size / 2);
    axis.forEach((point, i) => {
      ctx.strokeStyle = "#2563eb";
      ctx.beginPath();
      ctx.moveTo(0, point.y);
      ctx.lineTo(image.naturalWidth, point.y);
      ctx.setLineDash([size * 2, size]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "#2563eb";
      ctx.font = `${size * 3}px sans-serif`;
      ctx.fillText(`osa ${i + 1}`, size, point.y - size);
    });
    groups.forEach((group, i) => {
      if (group.fixed) return;
      ctx.fillStyle = "#dc2626";
      ctx.strokeStyle = "#dc2626";
      ctx.beginPath();
      ctx.arc(group.x, group.yMean, size, 0, Math.PI * 2);
      ctx.fill();
      if (group.ySd !== null) {
        ctx.beginPath();
        ctx.moveTo(group.x, group.yMean);
        ctx.lineTo(group.x, group.ySd);
        ctx.stroke();
      }
      ctx.font = `${size * 3}px sans-serif`;
      ctx.fillText(String(i + 1), group.x + size * 1.5, group.yMean - size);
    });
  }

  function refresh() {
    groups.forEach((group, i) => {
      if (!group.fixed) {
        const mean = valueAt(group.yMean);
        const end = group.ySd === null ? null : valueAt(group.ySd);
        group.mean = mean;
        group.sd = end === null || mean === null ? null : Math.abs(end - mean);
      }
      group.row.querySelector("[data-cislo]").textContent = `${i + 1}.`;
      group.row.querySelector("[data-prumer]").textContent = fmt(group.mean);
      group.row.querySelector("[data-sd]").textContent = fmt(group.sd);
    });
    draw();
    serialize();
  }

  function serialize() {
    bodyField.value = JSON.stringify(groups.filter((g) => g.mean !== null).map((g) => ({
      prumer: g.mean, sd: g.sd,
      popis: g.row.querySelector("[name=popis]").value,
      pohlavi: g.row.querySelector("[name=pohlavi]").value,
      vek_od: g.row.querySelector("[name=vek_od]").value,
      vek_do: g.row.querySelector("[name=vek_do]").value,
      n: g.row.querySelector("[name=n]").value,
    })));
    if (!image) return;      // obnovené skupiny: kalibrace zůstává z prvního odeslání
    calibrationField.value = JSON.stringify({
      osa: axis.map((p, i) => ({y: Math.round(p.y), hodnota: number(axisInputs[i].value)})),
      body: groups.map((g) => ({x: Math.round(g.x), prumer: Math.round(g.yMean),
                                sd: g.ySd === null ? null : Math.round(g.ySd)})),
      obrazek: {sirka: image.naturalWidth, vyska: image.naturalHeight},
    });
  }

  function addGroup(x, y, fixed) {
    const row = template.content.firstElementChild.cloneNode(true);
    const group = {x, yMean: y, ySd: null, row, mean: null, sd: null, fixed: Boolean(fixed)};
    row.querySelector("[data-smazat]").addEventListener("click", () => {
      groups = groups.filter((g) => g !== group);
      row.remove();
      if (state === "sd") setState("prumer");
      refresh();
    });
    row.querySelectorAll("input, select").forEach((el) => el.addEventListener("input", serialize));
    list.appendChild(row);
    groups.push(group);
    return group;
  }

  function point(event) {
    const box = canvas.getBoundingClientRect();
    return {x: (event.clientX - box.left) * canvas.width / box.width,
            y: (event.clientY - box.top) * canvas.height / box.height};
  }

  canvas.addEventListener("click", (event) => {
    if (!image) return;
    const p = point(event);
    if (state === "osa") {
      axis.push({y: p.y});
      if (axis.length === 2) setState("prumer");
    } else if (state === "prumer") {
      addGroup(p.x, p.y);
      setState("sd");
    } else if (state === "sd") {
      groups[groups.length - 1].ySd = p.y;
      setState("prumer");
    }
    refresh();
  });

  resetAxis.addEventListener("click", () => {
    axis = [];
    setState(image ? "osa" : "obrazek");
    refresh();
  });
  axisInputs.forEach((el) => el.addEventListener("input", refresh));

  function load(file) {
    if (!file || !file.type.startsWith("image/")) return;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      image = img;
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      frame.hidden = false;
      axis = [];
      groups.forEach((g) => g.row.remove());
      groups = [];
      setState("osa");
      refresh();
    };
    img.src = url;
  }

  fileInput.addEventListener("change", () => load(fileInput.files[0]));
  document.addEventListener("paste", (event) => {
    const item = [...(event.clipboardData || {}).items || []].find((i) => i.type.startsWith("image/"));
    if (item) {
      event.preventDefault();
      load(item.getAsFile());
    }
  });
  root.querySelector("form").addEventListener("submit", serialize);

  // skupiny vrácené serverem po chybě (bez obrázku, s hodnotami, které už spočítal prohlížeč)
  let restored = [];
  try {
    restored = JSON.parse(bodyField.value || "[]");
  } catch (error) {
    restored = [];
  }
  (Array.isArray(restored) ? restored : []).forEach((data) => {
    const mean = number(data.prumer);
    if (mean === null) return;
    const group = addGroup(null, null, true);
    group.mean = mean;
    group.sd = number(data.sd);
    ["popis", "pohlavi", "vek_od", "vek_do", "n"].forEach((name) => {
      group.row.querySelector(`[name=${name}]`).value = data[name] ?? "";
    });
  });
  setState(groups.length ? "obnoveno" : "obrazek");
  if (groups.length) refresh();
})();
