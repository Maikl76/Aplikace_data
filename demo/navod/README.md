# Průvodce genetikou – snímky a video

Průvodce v aplikaci (Genetika → Jak genetika funguje → *Průvodce se snímky*)
a video ke každé kapitole vznikají z jednoho souboru na kapitolu:
`apps/genetics/navod/<kapitola>.json`. Stránka v aplikaci z něj bere texty
a vysvětlivky, skript `navod.js` podle něj na ukázkové instanci projde
stejné kroky a vyrobí snímky s očíslovanými značkami i video s titulky.
Návod a video se tak nerozejdou.

Všechno běží nad **dočasnou databází se smyšlenými daty** (ukázková
instance + `priprava.py`), která po skončení zaniká. Skutečná data ani
data PRODEF se nepoužijí; účty v průvodci (Jana Příkladová, Karel Vzorový)
jsou smyšlené.

## Vyrobení

```bash
bash demo/navod/vyrobit.sh revize            # snímky → static/navod/genetika/revize-*.webp
NAVOD_VEN=~/videa bash demo/navod/vyrobit.sh revize --video   # navíc ~/videa/genetika-revize.mp4
```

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
  "slug": "revize", "poradi": 4, "nazev": "…", "kratce": "…", "uvod": "…",
  "role": {"laborantka": "Laborant nebo metodik", "garant": "Garant oblasti"},
  "kroky": [{
    "id": "prehled", "nazev": "…", "jako": "laborantka",
    "url": "/genetika/revize/karta/{karta_cyp1a2}/",
    "text": ["odstavec", "…"],
    "znacky": [{"tlacitko": "Pokračovat", "popis": "co to dělá"}],
    "vyrez": [{"prvek": "h1"}],
    "akce": [{"klik": {"tlacitko": "Přijmout návrh"}, "popis": "titulek ve videu"}]
  }]
}
```

- `jako` – účet z `priprava.py` (`spravce`, `laborantka`, `garant`); `role` ho popíše.
- `{…}` v adrese – cíle, které zapíše `priprava.py` (pk karet, klíče úkolů).
- Prvek se hledá jedním z klíčů: `tlacitko` (tlačítko či odkaz podle textu),
  `radek` (řádek tabulky s textem), `karta` (karta s nadpisem), `napis`
  (text; `"presne": true` pro přesnou shodu) nebo `prvek` (selektor Playwrightu).
- `znacky` – očíslované na snímku i ve vysvětlivkách, ve videu po jedné s titulkem.
- `vyrez` – co má být na snímku navíc vidět (bez značky), např. název karty.
- `akce` – kliknutí po snímku, které posune stav pro další krok (přijmout návrh,
  poslat garantovi, schválit).

Novou kapitolu přidáte souborem v `apps/genetics/navod/`, případným
doplněním stavu v `priprava.py` a spuštěním `vyrobit.sh`; v aplikaci se
objeví sama.
