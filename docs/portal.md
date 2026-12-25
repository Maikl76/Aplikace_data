# Portál sportovce, zákonného zástupce a trenéra

Sportovec je subjektem údajů: má nárok vidět všechno o sobě, včetně toho,
kdo si jeho data zobrazil. Portál (`/muj/`) mu dává vlastní výsledky,
trendy, vydané zprávy pro sportovce, dotazník k dnešnímu měření, souhlasy
a sdílení s trenérem. Laboratoř v portálu nic nezadává.

## Jak sportovec získá účet

1. Laboratoř na kartě sportovce (**Účet a sdílení s trenérem**) vystaví
   **pozvánku** – pro sportovce, nebo pro zákonného zástupce nezletilého.
   Účet jde na kartě sportovce (Účet → *odebrat*) zase odpojit, třeba když
   zástupce končí po dosažení plnoletosti; účet bez sportovce se vypne.
2. Pozvánka je odkaz s QR kódem; platí 30 dní a jde použít jednou. Předává
   se osobně (vytištěná, naskenovaná z obrazovky) nebo e‑mailem, pokud má
   sportovec uložený kontakt a server umí posílat e‑maily (`EMAIL_HOST`).
3. Sportovec odkaz otevře, zadá e‑mail a heslo (aspoň 12 znaků) a účet je
   hotový. Rodič s účtem otevře pozvánku pro druhé dítě přihlášený – dítě
   se k účtu připojí.

Další dvě cesty, obě přes e‑mail (server musí umět posílat poštu,
`EMAIL_HOST`):

- **Po schválení objednávky** odejde pozvánka automaticky v potvrzení
  objednávky – dospělému pro sportovce, nezletilému pro zákonného zástupce.
  Nevyužitá pozvánka je vidět i na kartě sportovce.
- **Přihlášení e‑mailem** (odkaz na přihlašovací stránce): sportovec nebo
  rodič zadá e‑mail, který má laboratoř uložený. Má‑li už účet, přijde
  odkaz pro přihlášení (platí 30 minut); jinak pozvánka k založení účtu.
  Odpověď stránky je vždy stejná, takže nejde zkoušet, které adresy
  laboratoř zná; z jedné adresy jde poslat nejvýš pět žádostí za hodinu.

Bez e‑mailu zůstává jen pozvánka: kdokoli jiný by se mohl zaregistrovat
„jako“ sportovec.

**Zapomenuté heslo:** sportovec (rodič, trenér) se přihlásí odkazem z e‑mailu
(*Přihlásit se e‑mailem bez hesla* na přihlašovací stránce) a na stránce
*Účet* si nastaví nové heslo – staré k tomu nepotřebuje. Platí to jen pro
přihlášení odkazem a jen jednou; jinak změna hesla staré heslo vyžaduje.
Kde server neposílá e‑maily, vystaví laboratoř na kartě sportovce novou
pozvánku.

## Sdílení s trenérem

Tým v aplikaci je organizační skupina laboratoře, ne právní titul k datům.
Trenér vidí sportovce jen po dobu **aktivního sdílení**, jinak ani pod
kódem.

- Sdílení **potvrzuje sportovec nebo zákonný zástupce ve svém účtu**
  (Souhlasy a sdílení). Laboratoř i trenér o něj mohou jen požádat; žádost
  se sportovci ukáže k rozhodnutí.
- Sportovec si sdílení může zapnout i sám, výběrem trenéra ze seznamu.
- Potvrzením vzniká souhlas „Sdílení výsledků s trenérem“, odvolat ho jde
  kdykoli jedním tlačítkem; trenér od té chvíle nevidí nic.
- Při anonymizaci sportovce se sdílení odvolá a účty bez sportovce se vypnou.
- Trenér vidí u sportovce i **postavu** (změny, strany, složení těla, co se
  měřilo) – bez vrstvy omezení zátěže: sdílení je souhlas se sdílením
  výsledků, ne zdravotních údajů (viz `postava.md`).

## Nová zpráva: upozornění a otevření

Po vydání zprávy pro sportovce odejde e‑mail účtu sportovce a účtům
zákonných zástupců; po vydání zprávy pro trenéra trenérům s aktivním
sdílením. E‑mail nenese jméno ani výsledky, jen odkaz do portálu. Vyžaduje
poštovní server (`EMAIL_HOST`); bez něj laboratoř u zprávy vidí, že
upozornění neodešlo. Tlačítko *upozornit e‑mailem znovu* u vydané zprávy
pošle další, třeba až sportovec dostane účet.

Laboratoř u zprávy, v seznamu zpráv i na kartě sportovce vidí, kdy byla
zpráva v portálu poprvé otevřena (a kým). Zpráva pro lékaře se předává
jako dosud, se záznamem o předání a souhlasem.

Zprávu vydanou omylem laboratoř **stáhne z oběhu** (stránka zprávy, účet
s oprávněním vydávat, s důvodem): sportovci i trenérovi z portálu zmizí –
ze seznamu i z přímého odkazu v dřívějším e‑mailu – a v laboratoři zůstane
v archivu jako stažená. Opravená zpráva se vydá jako nová verze a upozornění
na ni odejde znovu.

## Co sportovec vidí

- klíčové ukazatele s posouzením proti pásmu chyby měření, srovnáním od
  začátku sezóny, s osobním maximem a za 12 měsíců, s větou „co to znamená“
  (když ji laboratoř doplnila v Metodice testování → Další nastavení → Popisy pro klienta), trendy
  s čarou cíle, seznam měření a „Jak testy probíhají“,
- cíle domluvené s laboratoří a trenérem: cílová hodnota, dokdy, postup
  a kolik zbývá (viz `docs/srovnani-a-cile.md`),
- doporučení z poslední zprávy pro sportovce a jak se plnila (plnění
  posuzuje laboratoř při dalším měření; viz `docs/souhrn-za-obdobi.md`),
- souhrnné zprávy za období vedle zpráv z jednotlivých měření,
- slovníček pojmů (MDC, zlepšení, sezóna, maximum, cíl, norma),
- vydané zprávy **pro sportovce** (zprávy pro trenéra a lékaře ne), včetně
  zprávy z genetického vyšetření; zpráva z testování se otevře jako **živá
  verze** pro telefon (karty ukazatelů se „šum, nebo skutečná změna“,
  interaktivní grafy, vysvětlivky na dotek) s tlačítkem Tisková podoba;
  odtud jde zprávu vytisknout nebo uložit jako PDF – viz `docs/zpravy.md`,
- dotazník RPE k dnešnímu měření (stejný formulář jako přes QR kód),
- souhlasy, které laboratoř eviduje; souhlas s **genetickými daty** si dospělý
  sportovec uděluje a odvolává sám (odvolání smaže uložené genotypy); ke
  genetické zprávě tam vybere svůj hlavní cíl, celý dotazník je nepovinný –
  viz `docs/genetika.md`,
- **kdo se díval**: posledních 40 záznamů auditu k jeho datům,
- **Nápověda** v menu portálu: jak číst výsledky a zprávu (šipky, pásmo chyby
  měření, „nelze posoudit“), jak zprávu vytisknout nebo uložit jako PDF,
  sdílení s trenérem, souhlasy, účet a heslo. Trenér má svou. Je psaná pro
  klienta – návod laboratoře (stránka O aplikaci) se v portálu neukazuje.

Účty portálu nemají přístup do obrazovek laboratoře ani do administrace;
každý pokus je přesměruje zpět do portálu.

## Portál trenéra

Účet trenéra zakládá správce na stránce Kolegové (role Trenér, jméno
a příjmení; trenér si heslo nastaví z jednorázového odkazu). Trenér v portálu (`/trener/`) vidí:

- jen sportovce, kteří mu sdílení potvrdili – jménem, s klíčovými
  ukazateli, trendy, stranovými rozdíly a seznamem měření,
- přehled skupiny po bateriích testů (poslední hodnota, změna proti minule
  nad pásmem chyby měření, průměr skupiny),
- vydané zprávy **pro trenéra** (zpráva z testování jako živá verze, jako
  u sportovce); zprávy pro sportovce a lékaře ne.
- **týmové zprávy** pro něj (skupina za období: přehled týmu, rozložení, na koho
  se zaměřit, další testování) – jen se sportovci, kteří mu výsledky sdílejí;
  když některý z nich sdílení ukončí, zpráva se zavře (viz `docs/zpravy.md`).

O sdílení žádá **kódem sportovce** (sportovec ho má na QR kartě a ve svém
účtu). Dokud sportovec žádost nepotvrdí, trenér nevidí nic, ani jméno.
Každé zobrazení se zapisuje do auditu a sportovec ho vidí v „Kdo se díval“.
