# Zprávy: bloky, skladba a šablony

Zpráva pro klienta je hlavní výstup aplikace. Neskládá se pevně – je to
**stavebnice z bloků**. Metodik vybere, co do zprávy patří, v jakém pořadí
a co v každém bloku ukázat; výchozí skladbu mu připraví šablona pro sport
a čtenáře.

## Bloky

Každá část zprávy je blok s vlastními daty a volbami. Zpráva z testovacího
dne má tyto bloky:

| Blok | Co ukazuje | Volby |
|---|---|---|
| **Hlavička** (vždy první) | číslo zprávy, sportovec, sport, věk v den měření, datum, podmínky dne | podmínky dne |
| **Souhrn** | souvislý text – napíše ho model nebo šablona, metodik ho upraví | – |
| **Výsledky testů** | tabulky všech testů: hodnota, minule, změna proti MDC, norma | jen klíčové ukazatele, co ukazatele znamenají, vysvětlivky |
| **Vývoj v čase** | srovnání s výchozím měřením, začátkem sezóny, osobním maximem a za 12 měsíců; cíle; grafy | tabulka, cíle, grafy, nejvýš N grafů |
| **Postava a stranové rozdíly** | postava (změny, strany, složení těla), graf a tabulka asymetrií | postava, graf, tabulka |
| **Nálezy** (povinné) | nálezy z pravidel a nálezy bez doporučení | – |
| **Doporučení** (povinné) | doporučení z pravidel, komentář diagnostika, plnění minulých doporučení | plnění minulých doporučení |
| **Souvislost s genetickým vyšetřením** | jen s vydanou genetickou zprávou a souhlasem | – |
| **Citované zdroje** (vždy) | články, o které se opírají nálezy a souhrn; omezení přenositelnosti | – |
| **Doložka** (vždy poslední) | posouzení kontraindikací lékařem, kdo zprávu vydal | – |

Kapitoly se číslují průběžně – vypnutý blok číslo nezabere. Výchozí skladba
odpovídá dosavadní pevné podobě zprávy (kapitoly 1–6, genetika jako 7.).

## Skladba u konkrétní zprávy

Na stránce zprávy je karta **Skladba zprávy** (co ve zprávě bude) a tlačítko
**Upravit skladbu**. Skladatel má vlevo bloky – zapnout, vypnout, posunout
šipkami, nastavit, přidat z knihovny, odebrat – a vpravo náhled zprávy, který
se po uložení obnoví. **Vrátit skladbu ze šablony** zahodí úpravy u zprávy.

Pojistky:

- **Hlavička** je vždy první, **doložka** vždy poslední, **citované zdroje**
  vždy, když zpráva cituje (souhrn na ně odkazuje čísly).
- **Nálezy a doporučení z pravidel** jdou skrýt jen **s důvodem** (když
  nějaké jsou). Důvod zůstane ve skladbě zprávy, v auditu, na stránce zprávy
  („Skryto: Nálezy – …“) a ve strojově čitelné příloze vydané zprávy. Když
  skryté nálezy nebo doporučení dál zmiňuje souhrn (napsaný před skrytím),
  skladatel upozorní, ať ho metodik upraví.
- Hodnoticí věty s čísly dávají dál jen pravidla a text, který prošel
  kontrolou čísel – bloky jen ukazují data.
- **Vydaná zpráva** skladbu nemění (jako text a snímek nálezů); oprava je nová
  verze, která skladbu převezme.

Skladbu upravuje, kdo smí tvořit koncepty zpráv (oprávnění *koncepty zpráv*).

## Šablony zpráv

**Metodika testování → Šablony zpráv**: výchozí skladba pro sport nebo
zaměření (či obecně) a pro čtenáře – sportovec, trenér, lékař. Koncept zprávy
vznikne podle nejkonkrétnější šablony:

1. šablona sportu sportovce pro daného čtenáře,
2. jinak obecná šablona pro čtenáře,
3. jinak výchozí skladba.

U zprávy je vidět, podle čeho skladba vznikla („Skladba podle: šablona
Florbal – pro trenéra (upraveno u zprávy)“).

- **Kdo:** šablonu sportu upravuje metodik toho sportu (*nastavení sportů*
  a sport v rozsahu účtu), obecnou správce nebo účet se všemi sporty – stejně
  jako pravidla a normy. Ostatní šablony jen čtou.
- **Předvolby:** dosavadní podoba zprávy, pro sportovce (stručně
  a srozumitelně), pro trenéra, pro lékaře / fyzioterapeuta.
- Šablona **nálezy ani doporučení z pravidel skrýt nesmí** – to jde jen
  u konkrétní zprávy s důvodem.
- **Náhled** šablony ukáže poslední testovací den sportu (souhrn napíše model
  až u skutečné zprávy).
- **Smazání** šablony: nové zprávy pak vzniknou podle obecné šablony nebo
  výchozí skladby. Změna ani smazání šablony už vzniklé zprávy nemění.
- Šablony se **přenášejí s nastavením** (Nastavení → Přenos) – kdo upravil,
  jen celé jméno. Smazání sportu smaže i jeho šablony (stránka to řekne
  předem).

## Pro programátora

- Registr bloků `apps/reports/blocks.py` – `BlockType` (klíč, název, skupina,
  šablona, volby `Option`, povinnost `vzdy` / `s_duvodem`, pevná pozice),
  `normalize` (platná skladba), `instances` (bloky k vykreslení s čísly
  kapitol), `from_post`, `add`, `remove`, `missing_reasons`,
  `hidden_with_reason`, `mentions_hidden`; šablony `composition_for`,
  `normalize_template`, `presets` / `preset`.
- Model `Report.composition` (skladba), `Report.composition_source`
  (podle čeho vznikla), `ReportTemplate` (organizace, druh zprávy, čtenář,
  sport nebo obecná, skladba, kdo upravil). Migrace `0015_skladba_zpravy`,
  `0016_sablony_zprav`.
- Šablony bloků `templates/reports/bloky/*.html`; `templates/reports/report.html`
  je jen obal, který bloky vykreslí v pořadí skladby. Filtry `klicove`
  a `prvnich` v `apps/reports/templatetags/bloky.py`.
- Pohledy: `report_compose` (skladatel u zprávy), `apps/reports/template_views.py`
  (přehled, editor a náhled šablony). Náhledy smí do rámu jen na stejné adrese.
- Testy: `tests/test_zpravy_skladba.py`, `tests/test_zpravy_sablony.py`.
