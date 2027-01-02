# Kdo za co odpovídá

Každý má vědět, za co odpovídá a co má udělat jako další. Proto má každý produkt a sport svého
metodika a aplikace všude ukazuje **jeden další krok** – v seznamu produktů a sportů i u Asistentky
(*Co teď*). Všude je stejný, protože se počítá z téhož (`apps/catalog/answers.py`,
`sport_state.py`, `docs/metodika.md`).

Kdo odpovídá, je napsáno u každého řádku v **Metodika testování → Produkty** a **Sporty**
(*odpovídá Eva Nováková*, nebo *nikdo neodpovídá*). Samostatná stránka *Kdo za co odpovídá* zanikla,
její adresa vede na produkty.

## Kdo odpovídá

- **Správce** smí všechno a na začátku určí odpovědné: v *Nastavení → Kolegové* vybere u metodika
  produkty a sporty; u produktu to jde i v *Dalších možnostech produktu*.
- **Metodik produktu** připraví, co klient dostane, které testy se měří a čtyři otázky u každého
  hlavního výsledku. O svých výsledcích **rozhoduje sám** – bez dalšího schválení; aplikace si
  u záznamu pamatuje, kdo, kdy a podle čeho rozhodl. Rozhoduje o odpovědi pro všechny i pro
  sport, který má v rozsahu účtu.
- **Metodik sportu** upřesní, co se v jeho sportu liší: které testy se měří, na čem záleží, hodnota
  jen pro ten sport a co pomáhá v tréninku. Je to nepovinné – zpráva platí i bez toho.
- Za produkt odpovídá aktivní metodik, který ho má v rozsahu (všechny produkty, nebo vybrané)
  **a** má zapnuté nastavení testů; za sport aktivní metodik se sportem v rozsahu **a** nastavením
  sportů. Metodik bez nastavení jen čte. Účet bez nastaveného přístupu má výchozí šablonu role.
- **Za co nikdo neodpovídá, nastavuje jen správce** – v seznamu je to zvýrazněné. Pracoviště bez
  metodiků nastavuje celé správce a seznam to neukazuje jako chybu.
- Kdo za výsledek neodpovídá, může hodnotu **navrhnout**. U návrhu je vidět, kdo rozhodne.

Tatáž pravda (`access.Responsibility`) platí všude: jméno u produktu, sportu a testu, rozhodování
o normách, MDC a pravidlech i další kroky.

## Přehled správce a Asistentka

- Za co neodpovídá žádný metodik, vidí správce na Přehledu v části *Čeká na správce*
  ([nastaveni.md](nastaveni.md)); odkaz vede na Kolegy, kde odpovědné určí. Na pracovišti bez
  metodiků tam má místo toho další krok u produktů.
- Asistentka (*Co teď*, skupina *Metodika testování*) radí metodikovi jeden další krok u jeho
  **produktů**, přečtené **články**, které čekají na rozhodnutí, a nepovinně jeho **sporty**;
  správci totéž u toho, za co nikdo neodpovídá.
- Stránky metodiky vlastní postup nemají – co je na řadě, říká produkt a sport.

## Pro vývojáře

- `apps/core/access.py` – `Responsibility`: `for_family`, `for_products`, `for_sport`,
  `family_is_mine`, `sport_is_mine`, `active` (na pracovišti je aspoň jeden odpovědný metodik).
- `apps/catalog/responsibility.py` – řádky (`kind_rows`, `sport_rows`), jeden další krok
  `product_step` a `sport_step` (krok má navíc `owner` a `mine`), `without_owner` (názvy bez
  odpovědného pro Přehled) a `method_steps` (kroky pro Asistentku, `apps/assistant/todo.py`).
- Testy: `tests/test_odpovednosti.py`.
