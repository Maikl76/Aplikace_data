# Postava klienta

Na kartě klienta, v portálu trenéra a ve zprávě z testování je postava.
Ukazuje, **co se kde na těle měřilo a jak se to mění**. Je neutrální a podle
čísel se nemění – žádné „tloustnutí“ ani „hubnutí“ podle hmotnosti nebo tuku.
Mění se jen barvy a popisky.

**Podklad podle pohlaví klienta** (Upravit klienta): ilustrace muže nebo
ženy, přes kterou jsou průsvitné barevné značky míst. Když pohlaví není
uvedené (*Jiné / neuvedeno*), je místo ilustrace neutrální kresba z tvarů
se stejnými vrstvami. Místa bez dat zůstanou na ilustraci čistá.

Pohled je **zezadu**: levá strana klienta je vlevo (nic se nepřepočítává
zrcadlově) a jsou vidět záda. Vedle barvy je vždy i text – popisek s vodicí
čarou, tabulka vedle postavy a při najetí myší vysvětlení.

## Co na postavu patří

Jen ukazatele, které mají místo na těle:

- **oblast u metriky** (*Na postavě* v průvodci *Nový test*, v administraci
  *Oblast těla*): rameno, paže, předloktí a ruka, trup, záda a páteř, kyčel,
  dolní končetina, stehno, koleno, bérec a lýtko, kotník a chodidlo, hlava a krk.
  Strana se bere z měření (levá, pravá; oboustranná hodnota končetiny patří
  oběma stranám);
- **segment složení těla** (paže, noha, trup) – rozhoduje segment, ne metrika.
  Vlastní segment pojmenovaný jako oblast (např. „stehno“) se také najde.

Celkové ukazatele (VO2max, sprint, výška výskoku, Wingate) na postavu nepatří –
místo na těle by o nich nic neříkalo. Zůstávají v dlaždicích, grafech
a tabulkách.

Výchozí katalog má oblast u stisku ruky (předloktí), izokinetiky ramene a flexe
ramene z box liftu (rameno), IMTP, sil CMJ po stranách a stoje na jedné noze
(dolní končetina), kyčle, kolena a zad z box liftu. Stávajícím instalacím ji
doplnila migrace; správce ji může změnit nebo smazat a aktualizace jeho volbu
nepřepíše.

**Dominantní / nedominantní strana** (např. z importu složení těla) se převede
podle dominantní strany klienta (Upravit klienta). Když ji klient nemá,
je hodnota na obou stranách a karta na to upozorní.

## Vrstvy

| Vrstva | Co ukazuje | Kde |
|---|---|---|
| **Změny** | poslední hodnota proti minulému měření téhož ukazatele, posouzená proti MDC: ↑ zlepšení, ↓ zhoršení, ↕ posun (ukazatel bez směru); šedá = v pásmu chyby měření, čárkovaně = chybí MDC | karta, trenér, zpráva |
| **Proti výchozímu** | totéž proti výchozímu měření (je-li nastavené) | karta, trenér, zpráva |
| **Strany** | rozdíl levé a pravé strany v % silnější strany; nad 10 % (stejný práh jako tabulka stranových rozdílů; výjimku pro hrající paži má jen tabulka a zpráva) je označená slabší strana („slabší o 14 %“), u ukazatelů, kde je nižší lepší (výchylka ve stoji), horší strana | karta, trenér, zpráva |
| **Složení těla** | segmenty z posledního měření složení (u trupu po polovinách „L / P“) | karta, trenér, zpráva |
| **Co se měřilo** | kde a kdy naposledy; datum u místa, kde je starší než poslední měření | karta, trenér |
| **Omezení zátěže** | kde platí omezení od lékaře (část těla a strana z vyšetření) | **jen laboratoř** |

Popisek je jen u podstatného (změna nad chybu měření, rozdíl stran, hodnota
segmentu), aby postava nebyla zahlcená. Tabulka vedle postavy ukazuje
podstatné řádky; ostatní ukáže *Ukázat i ukazatele beze změny*. Klepnutí na
místo postavy tabulku zúží na to místo.

## Zpráva

Ve zprávě z testování je postava v oddílu **4. Postava a stranové rozdíly** –
k datu měření (pozdější hodnoty do zprávy nepatří): změny, proti výchozímu,
strany a složení těla, jako statické obrázky stejné na obrazovce, papíře
i v PDF. Obrázek postavy je ve zprávě vložený přímo (JPG v SVG), takže PDF
nepotřebuje přístup na server a zpráva poslaná dál je úplná.

## Omezení zátěže a soukromí

Aplikace neukládá nálezy ani diagnózy. U vyšetření jde nepovinně zapsat **kde**
omezení platí (např. levé koleno) – jen provozní údaj, aby ho laboratoř viděla
na postavě. Vrstvu vidí jen účet s přístupem k externím vyšetřením. **Trenér
ani zpráva ji nedostanou**: sdílení s trenérem je souhlas se sdílením výsledků,
ne zdravotních údajů.

## Pro vývojáře

- `apps/analytics/body_map.py` – místa (`place_keys`, `region_of`), řady
  ukazatelů s místem na těle (hodnota dne stejně jako na kartě a ve zprávě)
  a vrstvy (`build`).
- `apps/reports/body_svg.py` – kresba SVG (`body_svg`), legenda a `figure()`
  pro stránky a zprávu. Barvy v atributech jsou pro PDF; v aplikaci je přebíjejí
  třídy `pm-*` (kresba) a `pmo-*` (značky přes ilustraci) ze `static/css/app.css`
  (i tmavý režim; ilustrace je v tmavém režimu ztlumená).
- Ilustrace: `static/img/postava/muz-zezadu.*` a `zena-zezadu.*` – WebP
  s průhledným pozadím pro stránky, JPG na bílé pro zprávu a PDF; 1000 px
  vysoké, postava zesvětlená (stejný jas u obou), aby přes ni vynikly barvy.
  Značky míst jsou v `FIGURES` v pixelech obrázku pro levou stranu (pravá se
  zrcadlí), stejně tak body pro vodicí čáry popisků (`anchors`).
- **Výměna ilustrace:** nový obrázek musí mít stejné rozměry a stejně
  umístěnou postavu, jinak je potřeba znovu nastavit souřadnice v `FIGURES`
  (kontrola: vykreslit všechna místa najednou a porovnat s obrázkem).
  Rozměry hlídá test `test_podklady_postavy_v_repozitari`.
- Šablona `templates/subjects/_postava.html` (karta klienta i portál trenéra),
  ve zprávě `templates/reports/report.html`.
- Testy: `tests/test_postava.py`.
