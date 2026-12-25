// Průvodce genetikou: z kapitoly apps/genetics/navod/<kapitola>.json vyrobí
//   --rezim snimky  snímky kroků s očíslovanými značkami (PNG, převod na WebP dělá vyrobit.sh),
//   --rezim video   video celé kapitoly s titulky, kurzorem a zvýrazněním (WebM).
// Obojí ze stejných kroků, takže návod v aplikaci a video se nerozejdou.
// Spouští ho demo/navod/vyrobit.sh nad dočasnou databází se smyšlenými daty
// (proměnné NAVOD_URL, NAVOD_HESLO, NAVOD_CILE).
'use strict';

const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const args = {};
process.argv.slice(2).forEach((a, i, all) => { if (a.startsWith('--')) args[a.slice(2)] = all[i + 1]; });
const ROOT = path.resolve(__dirname, '..', '..');
const KAPITOLA = JSON.parse(fs.readFileSync(
  path.join(ROOT, 'apps', 'genetics', 'navod', `${args.kapitola}.json`), 'utf8'));
const CILE = JSON.parse(fs.readFileSync(process.env.NAVOD_CILE, 'utf8'));
const BASE = process.env.NAVOD_URL || 'http://127.0.0.1:8777';
const HESLO = process.env.NAVOD_HESLO;
const VIDEO = args.rezim === 'video';
const VEN = args.ven;
const BARVA = '#e8590c';

// Na snímku celé stránky by se přilepená hlavička a menu opakovaly; ve videu zůstanou.
// Plovoucí tlačítko asistentky by překrývalo obsah.
const CSS = (VIDEO ? '' : 'header, [class*="sticky"] { position: static !important; }') + `
  #asistentka, [data-asist-otevrit] { display: none !important; }
  .navod-ramecek { position: absolute; border: 3px solid ${BARVA}; border-radius: 10px;
    box-shadow: 0 0 0 4px rgba(232, 89, 12, .18); pointer-events: none; z-index: 2147483000; }
  .navod-cislo { position: absolute; width: 28px; height: 28px; border-radius: 50%;
    background: ${BARVA}; color: #fff; font-family: inherit; font-size: 15px; font-weight: 700;
    line-height: 28px; text-align: center; box-shadow: 0 1px 4px rgba(0, 0, 0, .35);
    pointer-events: none; z-index: 2147483001; }
  #navod-titulek { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%);
    width: max-content; max-width: min(1040px, 88vw); background: rgba(17, 24, 39, .93);
    color: #fff; font-family: inherit; font-size: 21px; font-weight: 500; line-height: 1.45;
    padding: 12px 22px 14px; border-radius: 12px; box-shadow: 0 8px 28px rgba(0, 0, 0, .35);
    z-index: 2147483002; }
  #navod-titulek small { display: block; font-size: 13px; font-weight: 700; letter-spacing: .06em;
    text-transform: uppercase; color: #fdba74; margin-bottom: 3px; }
  #navod-kurzor { position: fixed; width: 26px; height: 26px; z-index: 2147483003;
    pointer-events: none; transition: left .8s ease-in-out, top .8s ease-in-out; }
  #navod-kurzor.klik::after { content: ""; position: absolute; left: -15px; top: -15px;
    width: 30px; height: 30px; border-radius: 50%; border: 3px solid ${BARVA};
    animation: navod-klik .6s ease-out forwards; }
  @keyframes navod-klik { from { transform: scale(.3); opacity: 1 } to { transform: scale(1.9); opacity: 0 } }
  #navod-karta { position: fixed; inset: 0; background: rgba(15, 23, 42, .95); color: #fff;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    text-align: center; gap: 14px; z-index: 2147483004; font-family: inherit; padding: 40px; }
  #navod-karta b { font-size: 15px; letter-spacing: .08em; text-transform: uppercase; color: #fdba74; }
  #navod-karta strong { font-size: 40px; font-weight: 700; }
  #navod-karta span { font-size: 22px; color: #cbd5e1; max-width: 880px; line-height: 1.45; }
`;
const KURZOR = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2l6.5 19 2.6-7.4L21 11z" '
  + 'fill="#111827" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';

const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const cteni = (text) => Math.min(9500, Math.max(2800, 62 * text.length));
let kurzor = { x: 640, y: 360 };

function adresa(url) {
  return BASE + url.replace(/\{(\w+)\}/g, (_, key) => {
    if (!(key in CILE)) throw new Error(`Cíl {${key}} chybí v ${process.env.NAVOD_CILE}`);
    return encodeURIComponent(CILE[key]);
  });
}

async function prihlasit(context, ucet) {
  await context.clearCookies();
  const page = await context.newPage();
  await page.goto(`${BASE}/ucet/prihlaseni/`);
  await page.fill('input[name="username"]', ucet);
  await page.fill('input[name="password"]', HESLO);
  await Promise.all([page.waitForNavigation(), page.click('button[type="submit"]')]);
  if (page.url().includes('/ucet/prihlaseni/')) throw new Error(`Přihlášení účtu ${ucet} se nepovedlo.`);
  await page.close();
}

async function pripravit(page) {
  await page.waitForLoadState('networkidle');
  await page.addStyleTag({ content: CSS });
  await page.evaluate(() => document.fonts.ready);
}

async function najit(page, z) {
  let loc;
  if (z.prvek) loc = page.locator(z.prvek);
  else if (z.tlacitko) {
    loc = page.getByRole('button', { name: z.tlacitko }).or(page.getByRole('link', { name: z.tlacitko }));
  } else if (z.radek) loc = page.locator('tr', { hasText: z.radek });
  else if (z.karta) loc = page.locator('h1, h2, h3', { hasText: z.karta });
  else if (z.napis) loc = page.getByText(z.napis, { exact: !!z.presne });
  else throw new Error(`Značka bez prvku: ${JSON.stringify(z)}`);
  loc = loc.filter({ visible: true }).first();
  try {
    await loc.waitFor({ state: 'visible', timeout: 8000 });
  } catch (err) {
    throw new Error(`Na ${page.url()} chybí ${JSON.stringify(z)} – změnila se stránka? Upravte kapitolu.`);
  }
  return loc;
}

// Rámeček (a číslo) kolem prvku; vrací obdélník v souřadnicích dokumentu.
async function ramecek(loc, z, cislo) {
  return loc.evaluate((el, opt) => {
    const cil = opt.karta ? (el.closest('.card') || el) : el;
    const r = cil.getBoundingClientRect();
    const pad = 6;
    const x = r.left + window.scrollX - pad;
    const y = r.top + window.scrollY - pad;
    const w = r.width + 2 * pad;
    const h = r.height + 2 * pad;
    const ram = document.createElement('div');
    ram.className = 'navod-ramecek navod-znacka';
    Object.assign(ram.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
    document.body.appendChild(ram);
    if (opt.cislo) {
      const c = document.createElement('div');
      c.className = 'navod-cislo navod-znacka';
      c.textContent = opt.cislo;
      Object.assign(c.style, { left: `${x - 14}px`, top: `${y - 14}px` });
      document.body.appendChild(c);
    }
    return { x: x - 16, y: y - 16, w: w + 22, h: h + 22 };
  }, { karta: !!z.karta, cislo });
}

// Obdélník prvku bez rámečku – co má být na snímku vidět navíc (např. název karty).
async function oblast(loc, z) {
  return loc.evaluate((el, karta) => {
    const r = (karta ? (el.closest('.card') || el) : el).getBoundingClientRect();
    return { x: r.left + window.scrollX - 8, y: r.top + window.scrollY - 8,
      w: r.width + 16, h: r.height + 16 };
  }, !!z.karta);
}

const smazatZnacky = (page) => page.evaluate(
  () => document.querySelectorAll('.navod-znacka').forEach((e) => e.remove()));

async function snimek(page, nazev, boxes) {
  const mainEl = await page.$('main');
  const main = mainEl ? await mainEl.boundingBox() : null;
  const doc = await page.evaluate(() => ({ x: window.scrollX, y: window.scrollY,
    w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight }));
  const top = Math.max(0, Math.min(...boxes.map((b) => b.y)) - 18);
  const bottom = Math.min(doc.h, Math.max(...boxes.map((b) => b.y + b.h)) + 18);
  let left = Math.max(0, Math.min(...boxes.map((b) => b.x)) - 24);
  let width = Math.min(doc.w, Math.max(...boxes.map((b) => b.x + b.w)) + 24) - left;
  if (main && width > 0.55 * main.width) {   // v aplikaci celá šířka obsahu, úzký výřez zůstane úzký
    left = main.x + doc.x;
    width = main.width;
  }
  const clip = { x: left, y: top, width, height: bottom - top };
  await page.screenshot({ path: path.join(VEN, `${nazev}.png`), fullPage: true, clip });
}

// --- video -----------------------------------------------------------------------------

async function titulek(page, nadpis, text) {
  await page.evaluate(({ nadpis, text }) => {
    let t = document.getElementById('navod-titulek');
    if (!t) {
      t = document.createElement('div');
      t.id = 'navod-titulek';
      document.body.appendChild(t);
    }
    t.replaceChildren();
    const small = document.createElement('small');
    small.textContent = nadpis;
    t.append(small, document.createTextNode(text));
  }, { nadpis, text });
}

async function karta(page, nadpis, hlavni, popis, ms) {
  await page.evaluate(({ nadpis, hlavni, popis }) => {
    const k = document.createElement('div');
    k.id = 'navod-karta';
    for (const [tag, text] of [['b', nadpis], ['strong', hlavni], ['span', popis]]) {
      const e = document.createElement(tag);
      e.textContent = text;
      k.appendChild(e);
    }
    document.body.appendChild(k);
  }, { nadpis, hlavni, popis });
  await pause(ms);
}

async function kurzorNa(page, loc) {
  const box = await loc.boundingBox();
  const cil = { x: box.x + Math.min(box.width / 2, 60), y: box.y + box.height / 2 };
  await page.evaluate(({ z, cil, svg }) => {
    let k = document.getElementById('navod-kurzor');
    if (!k) {
      k = document.createElement('div');
      k.id = 'navod-kurzor';
      k.innerHTML = svg;
      Object.assign(k.style, { left: `${z.x}px`, top: `${z.y}px` });
      document.body.appendChild(k);
      k.getBoundingClientRect();          // výchozí poloha, pak teprve přesun
    }
    Object.assign(k.style, { left: `${cil.x}px`, top: `${cil.y}px` });
  }, { z: kurzor, cil, svg: KURZOR });
  kurzor = cil;
  await pause(950);
}

async function najet(page, loc) {
  await loc.evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center' }));
  await pause(800);
}

async function kliknout(page, a, nadpis) {
  const loc = await najit(page, a.klik);
  if (VIDEO) {
    await najet(page, loc);
    await kurzorNa(page, loc);
    await page.evaluate(() => document.getElementById('navod-kurzor').classList.add('klik'));
    await pause(500);
  }
  await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), loc.click()]);
  await pripravit(page);
  if (VIDEO) {
    await titulek(page, nadpis, a.popis);
    await pause(cteni(a.popis));
  }
}

// --- průchod kapitolou -------------------------------------------------------------------

(async () => {
  fs.mkdirSync(VEN, { recursive: true });
  // česká data a ovládací prvky (pole data, výběr souboru) – jazyk bere Chromium z prostředí
  const browser = await chromium.launch({ args: ['--lang=cs-CZ'],
    env: { ...process.env, LANG: 'cs_CZ.UTF-8', LANGUAGE: 'cs', LC_ALL: 'cs_CZ.UTF-8' } });
  const videoDir = path.join(VEN, 'nahravky');
  const context = await browser.newContext(VIDEO
    ? { viewport: { width: 1280, height: 720 }, locale: 'cs-CZ',
      recordVideo: { dir: videoDir, size: { width: 1280, height: 720 } } }
    : { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1.5, locale: 'cs-CZ' });
  const page = await context.newPage();
  page.on('dialog', (dialog) => dialog.accept());     // „Opravdu…?“ patří k ukazované akci
  let ucet = null;

  for (const [i, krok] of KAPITOLA.kroky.entries()) {
    const kdo = KAPITOLA.role[krok.jako];
    if (krok.jako !== ucet) {
      if (VIDEO && ucet) {
        await karta(page, `Krok ${i + 1}`, kdo,
          `Dál pokračuje ${kdo.toLowerCase()} – smyšlený účet ukázkové instance.`, 3200);
      }
      await prihlasit(context, krok.jako);
      ucet = krok.jako;
    }
    const cil = adresa(krok.url);
    if (page.url() !== cil) await page.goto(cil);
    await pripravit(page);
    const nadpis = `Krok ${i + 1} · ${kdo}`;

    if (VIDEO) {
      if (i === 0) {
        await karta(page, 'Genetika · průvodce', KAPITOLA.nazev,
          `${KAPITOLA.kratce} Ukázková instance, smyšlená data.`, 4200);
        await page.evaluate(() => document.getElementById('navod-karta').remove());
      }
      await titulek(page, nadpis, krok.nazev);
      await pause(2800);
      for (const z of krok.znacky) {
        const loc = await najit(page, z);
        await najet(page, loc);
        await kurzorNa(page, loc);
        await ramecek(loc, z, 0);
        await titulek(page, nadpis, z.popis);
        await pause(cteni(z.popis));
        await smazatZnacky(page);
      }
    } else {
      const boxes = [];
      for (const [n, z] of krok.znacky.entries()) {
        boxes.push(await ramecek(await najit(page, z), z, n + 1));
      }
      for (const z of krok.vyrez || []) boxes.push(await oblast(await najit(page, z), z));
      await snimek(page, `${KAPITOLA.slug}-${krok.id}`, boxes);
      await smazatZnacky(page);
    }
    for (const a of krok.akce || []) await kliknout(page, a, nadpis);
  }

  if (VIDEO) {
    await karta(page, 'Konec kapitoly', KAPITOLA.nazev,
      'Celý návod se snímky: Genetika → Jak genetika funguje.', 3500);
    const nahravka = await page.video().path();
    await context.close();
    fs.copyFileSync(nahravka, path.join(VEN, `${KAPITOLA.slug}.webm`));
    fs.rmSync(videoDir, { recursive: true, force: true });
  } else {
    await context.close();
  }
  await browser.close();
  console.log(`Kapitola ${KAPITOLA.slug}: ${VIDEO ? 'video' : 'snímky'} hotovo → ${VEN}`);
})().catch((err) => { console.error(err.message || err); process.exit(1); });
