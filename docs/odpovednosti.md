# Kdo za co odpovídá

*Metodika testování → Další nastavení → Kdo za co odpovídá* (`/nastaveni/odpovednosti/`).

Každý má vědět, za co odpovídá a co má udělat jako další. Proto má každý produkt a sport svého
metodika a aplikace všude ukazuje **jeden další krok** – v seznamu produktů, u Asistentky
(*Co teď*) i na téhle stránce. Všude je stejný, protože se počítá z téhož
(`apps/catalog/answers.py`, `docs/metodika.md`).

## Kdo odpovídá

- **Správce** smí všechno a na začátku určí odpovědné: v *Nastavení → Kolegové* vybere u metodika
  produkty a sporty; u produktu to jde i v *Dalších možnostech produktu*.
- **Metodik produktu** připraví, co klient dostane, které testy se měří a čtyři otázky u každého
  hlavního výsledku. O svých výsledcích **rozhoduje sám** – bez dalšího schválení; aplikace si
  u záznamu pamatuje, kdo, kdy a podle čeho rozhodl. Rozhoduje o obecné hodnotě i o hodnotě pro
  sport, který má v rozsahu účtu.
- **Metodik sportu** upřesní, co se v jeho sportu liší: balíček testů, co ve sportu rozhoduje (nároky),
  hodnota jen pro ten sport. Je to nepovinné – zpráva platí i bez toho.
- Za produkt odpovídá aktivní metodik, který ho má v rozsahu (všechny produkty, nebo vybrané)
  **a** má zapnuté nastavení testů; za sport aktivní metodik se sportem v rozsahu **a** nastavením
  sportů. Metodik bez nastavení jen čte. Účet bez nastaveného přístupu má výchozí šablonu role.
- **Za co nikdo neodpovídá, nastavuje jen správce** – na stránce je to zvýrazněné jako jeho první
  úkol (u produktu, když má testy). Pracoviště bez metodiků nastavuje celé správce a stránka to
  neukazuje jako chybu.
- Kdo za výsledek neodpovídá, může hodnotu **navrhnout**. U návrhu je vidět, kdo rozhodne.

Tatáž pravda (`access.Responsibility`) platí všude: jméno u produktu a u testu, rozhodování
o normách, MDC a pravidlech i další kroky.

## Stránka

- **Co je na řadě** – první věc u produktů a (nepovinně) u sportů přihlášeného: jedna věta, kdo za ni
  odpovídá, a tlačítko přímo na místo (třeba *Výška výskoku: Je to hodně, nebo málo?*). Když to není
  jeho, je tam *Čeká na: jméno*.
- **Vše / Jen moje**: metodikovi jeho řádky, správci řádky, za které nikdo neodpovídá.
- **Produkty**: kdo odpovídá, kolik má testů a hlavních výsledků, jak daleko je (*zpráva umí 3 z 8
  vět*) a co je na řadě. Počítají se testy v produktech a balíčcích. Produkt bez testů, který nikdo
  nezačal, na nikoho nečeká.
- **Sporty a zaměření**: z řetězu *Hodnocení sportu* (`apps/catalog/chain.py`) – balíček, nároky,
  u kolika výsledků zpráva řekne hodně/málo a skutečnou změnu, návrhy ke schválení, poznatky.
  Všechno je nepovinné upřesnění; povinné je jen, aby za sport někdo odpovídal.
- **Genetické oblasti** (garant, kdo upravuje karty, karty čekající na schválení) vidí správce,
  účet s genetikou a garant oblasti. **Knihovnu článků** vidí správce a účet, který ji upravuje.
- Stránka jen čte. Na vnějším vchodu se počítá bez interní reference a odkazy, které vedou jen do
  laboratoře (Kolegové), se nenabízejí.

## Přehled správce a Asistentka

- Za co neodpovídá žádný metodik, vidí správce na Přehledu v části *Čeká na správce*
  ([nastaveni.md](nastaveni.md)). Na pracovišti bez metodiků tam má místo toho další krok u produktů.
- Asistentka (*Co teď*, skupina *Metodika testování*) radí metodikovi jeden další krok u jeho
  **produktů**, přečtené **články**, které čekají na rozhodnutí, a nepovinně jeho **sporty**;
  správci totéž u toho, za co nikdo neodpovídá.
- Stránky metodiky (Testy, Normy, MDC, Pravidla, Sporty a balíčky…) vlastní postup nemají – co je
  na řadě, říká produkt.

## Pro vývojáře

- `apps/core/access.py` – `Responsibility`: `for_family`, `for_products`, `for_sport`,
  `family_is_mine`, `sport_is_mine`, `active` (na pracovišti je aspoň jeden odpovědný metodik).
- `apps/catalog/responsibility.py` – řádky (`kind_rows`, `sport_rows`, `domain_rows`,
  `library_row`), `overview`, `only_mine`, jeden další krok `product_step` a `sport_step` (krok má
  navíc `owner` a `mine`).
- `apps/catalog/responsibility_views.py`, šablony `templates/catalog/responsibilities.html`,
  `_responsibility_row.html`; kroky `templates/core/_steps.html` (`owner`, `mine`).
- `without_owner` (názvy bez odpovědného pro Přehled), `method_steps` (kroky pro asistentku),
  `apps/assistant/todo.py` (skupina `metodika`).
- Testy: `tests/test_odpovednosti.py`.
