# Průvodce genetikou – snímky a video

Průvodce v aplikaci (Genetika → Jak to funguje → *Totéž se snímky*)
a video ke každé kapitole vznikají z jednoho souboru na kapitolu:
`apps/genetics/navod/<kapitola>.json`. Stránka v aplikaci z něj bere texty
a vysvětlivky, skript `navod.js` podle něj na ukázkové instanci projde
stejné kroky a vyrobí snímky s očíslovanými značkami i video s titulky.
Návod a video se tak nerozejdou.

Všechno běží nad **dočasnou databází se smyšlenými daty** (ukázková
instance + `priprava.py`), která po skončení zaniká. Skutečná data se
nepoužijí; účty v průvodci (Jana Příkladová, Karel Vzorový) jsou smyšlené.

Kapitoly jsou tři a krátké, stejně jako sama genetika: *příprava* (garant a zápis
laboratoře), *geny* (čtyři otázky) a *klient* (tři kroky ke zprávě).

## Vyrobení

```bash
bash demo/navod/vyrobit.sh geny                   # snímky → static/navod/genetika/geny-*.webp
bash demo/navod/vyrobit.sh geny klient            # víc kapitol nad jednou připravenou databází
NAVOD_VEN=~/videa bash demo/navod/vyrobit.sh vse --video   # všechny kapitoly i s videi
```

Videa se jmenují `genetika-<pořadí>-<kapitola>.mp4` (např. `genetika-2-geny.mp4`),
takže se v pořadí kapitol i seřadí. AI je při výrobě vypnutá.

Potřebuje Python prostředí aplikace, Node s Playwrightem (Chromium)
a ffmpeg s kodeky libwebp a libx264. Snímky patří do repozitáře
(test `tests/test_genetika_navod.py` hlídá, že ke každému kroku jsou);
video do repozitáře nepatří – nahrajte ho na fakultní úložiště.

Po změně obrazovek stačí skript spustit znovu. Když prvek, na který
kapitola ukazuje, na stránce chybí, skript skončí chybou s adresou
a značkou – upravte kapitolu.

## Kapitola

```json
{
  "slug": "klient", "poradi": 3, "nazev": "…", "kratce": "…", "uvod": "…",
  "role": {"laborantka": "Laborant"},
  "kroky": [{
    "id": "zprava", "nazev": "…", "jako": "laborantka",
    "url": "/genetika/sportovec/{klient_zprava}/",
    "text": ["odstavec", "…"],
    "znacky": [{"prvek": "[data-ukazka]", "popis": "co to je"}],
    "vyrez": [{"prvek": "h1"}],
    "akce": [{"klik": {"tlacitko": "Vydat zprávu"}, "popis": "titulek ve videu"}]
  }]
}
```

- `jako` – účet z `priprava.py` (`spravce`, `laborantka`, `garant`); `role` ho popíše.
- `{…}` v adrese – cíle, které zapíše `priprava.py` (pk genů a klientů).
  Stav pro kapitolu připraví `priprava.py` podle `$NAVOD_KAPITOLA` (např. hotový gen, gen
  s návrhem kolegy a gen, který je na řadě, pro kapitolu Geny).
- Prvek se hledá jedním z klíčů: `tlacitko` (tlačítko či odkaz podle textu),
  `radek` (řádek tabulky s textem), `karta` (karta s nadpisem), `napis`
  (text; `"presne": true` pro přesnou shodu) nebo `prvek` (selektor Playwrightu).
- `znacky` – očíslované na snímku i ve vysvětlivkách, ve videu po jedné s titulkem.
- `vyrez` – co má být na snímku navíc vidět (bez značky), např. název karty.
- `akce` – kliknutí po snímku, které posune stav pro další krok (vydat zprávu).
- `"video": "https://…"` (nepovinné, u kapitoly) – odkaz na video kapitoly na
  fakultním úložišti; stránka kapitoly i úvod návodu pak ukážou tlačítko.

Novou kapitolu přidáte souborem v `apps/genetics/navod/`, případným
doplněním stavu v `priprava.py` a spuštěním `vyrobit.sh`; v aplikaci se
objeví sama.
