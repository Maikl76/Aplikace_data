# Nastavení: kolegové, pracoviště a co čeká na správce

Nastavení má v menu jen **správce**. Laborant, metodik ani výzkumník tu nic nenastavují; metodika,
genetika, zprávy, import a objednávky mají svoje další nastavení u sebe. Starý odkaz `/nastaveni/`
správci otevře Kolegové, ostatním Produkty.

Tři místa:

| Místo | Co tu je |
|---|---|
| **Kolegové** | kdo s aplikací pracuje, které klienty vidí a co smí |
| **Pracoviště** | název do hlavičky zpráv, týmy, co aplikace dělá a ukazuje ([moduly.md](moduly.md)) |
| **Další nastavení** | zálohy a provoz, přenos nastavení, historie, připomínky kolegů, dotazy asistentce, šifrovací klíče a jazykový model, přihlášení z internetu |

## Nový kolega: tři otázky na jedné stránce

*Nastavení → Kolegové → Nový kolega*. Úprava kolegy je tatáž stránka s vyplněnými odpověďmi.

1. **Kdo to je?** Jméno, příjmení a nepovinný e‑mail (chodí na něj týdenní stav pracoviště správci).
   Přihlašovací jméno navrhne aplikace, vlastní jde napsat při zakládání.
2. **Co bude dělat?** Laborant, metodik, výzkumník, trenér, nebo správce. Role předvyplní oprávnění.
3. **Které klienty uvidí?** Všechny, jen vybrané – podle sportu, podle produktu (i když sport
   nemají) nebo podle týmu – nebo žádné; a jestli i jejich jména.
4. Kdo nastavuje testy (metodik), má navíc otázku **Za které produkty odpovídá?**

Vedle otázek je pořád vidět, **co kolega uvidí a smí**: kolik klientů, a po větách, co smí a co ne.
Jednotlivá oprávnění a texty genů jsou schované pod *Upřesnit, co smí*. Podrobně
[pristupy.md](pristupy.md).

Po založení ukáže seznam kolegů **odkaz na heslo**. Kolega si jím nastaví heslo sám, platí 7 dní
a jednou. Dokud heslo nemá, je u jména *čeká na heslo* a tlačítko *Odkaz na heslo*. Na počítači
v laboratoři, kde má aplikace adresu `localhost`, odkaz jinde nefunguje; stránka to řekne a nabídne
otevřít ho rovnou tady.

Na stránce kolegy dole: nový odkaz na heslo (zapomenuté heslo), zrušit kód z telefonu, vypnout,
smazat a historie změn.

## Pracoviště

Jedno tlačítko *Uložit* uloží všechno. Sport týmu, ve kterém jsou klienti, se nemění – klientům by
zůstal původní sport a platily by pro ně jiné normy; založte nový tým a klienty přeřaďte. Smazáním
týmu klienti zůstanou, jen bez týmu. Komu byl z klientů vybraný jen ten tým, nevidí pak nikoho
a správce se to hned dozví.

## Čeká na správce

Na Přehledu nahoře vidí správce, co má udělat **právě on** – větou a tlačítkem. Když nic nečeká,
nic se neukazuje. Na čem pracuje metodik nebo laborant, tu není.

| Kdy | Co nabídne |
|---|---|
| záloha se nepovedla, je starší než 2 dny, nebo ještě neproběhla | *Zálohovat teď* |
| záloha leží jen na tomhle počítači; kopie je starší než týden | vybrat druhé místo, zálohovat ([provoz.md](provoz.md)) |
| na disku zbývají méně než 2 GB, denní údržba neběží, sledovaná složka se nehlídá | podrobnosti |
| chybí šifrovací klíč | jak ho doplnit |
| účet má pořád heslo z instalace (`zalozit.bat`) | změnit heslo |
| kolega nemá určené, které klienty uvidí | určit |
| za produkt nebo sport nikdo neodpovídá; bez metodiků další krok u produktů | určit, pokračovat |
| nová připomínka kolegy; správce je na pracovišti sám | přečíst; nový kolega |

Totéž má asistentka v *Co teď*.

## Připomínky kolegů

Kolega ji napíše v *Připomínce* vlevo dole (nebo u postupu na stránce). Správce ji má v *Další
nastavení → Připomínky kolegů* a počet nových je u Nastavení v menu. Odpověď vidí **i autor**: na téže
stránce, kde psal; na novou odpověď ho upozorní číslo u Připomínky.

## Historie

*Další nastavení → Historie*: kdo co otevřel, změnil, vydal, stáhl a smazal, po dnech a česky.
U opraveného čísla je i z kolika na kolik a proč, u účtu co kolega nově smí. Nahoře se vybere, co
ukázat (na začátku jen změny), a případně kolega, klient nebo den. Stejné záznamy hned po sobě jsou
jeden řádek s počtem. Nic se z ní nemaže.

Záznam (`AuditLog`) vede aplikace sama; `apps/core/history.py` ho jen překládá. Kdo přidá do
`record(…)` novou podrobnost, dá jí tamtéž české jméno, jinak neprojde `tests/test_historie.py`.
Technické rozhraní Djanga (`/admin/`) aplikace nikde nenabízí.

## Pro programátora

- `apps/core/colleague_form.py` – `Answers`: z formuláře, z uloženého účtu, věty do ukázky, kontrola
  a uložení; `colleague_views.py` stránky, `static/js/kolega.js` jen předvyplní roli a skryje otázky,
  které k ní nepatří. Ukázku píše server (`nahled=1`), takže se neliší od toho, co se uloží.
- `apps/core/workplace_views.py` – Pracoviště, Další nastavení, Zálohy a provoz, kopie zálohy.
- `apps/core/attention.py` – Čeká na správce; problémy provozu z `maintenance.status(...)["problems"]`.
- `apps/core/remark_views.py` – připomínky; `Remark.seen_at` = autor si odpověď přečetl.
- Testy: `tests/test_nastaveni_kolegove.py`, `tests/test_nastaveni_spravce.py`, `tests/test_kopie_zalohy.py`,
  `tests/test_historie.py`.
