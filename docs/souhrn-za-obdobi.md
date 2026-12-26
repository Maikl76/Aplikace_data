# Souhrn za období a plnění doporučení

## Souhrn za období

Zpráva z jednoho testovacího dne odpovídá na „jak dopadlo tohle měření“.
Souhrn za období (`Report.Kind.PERIOD`, `apps/reports/period.py`) odpovídá
na „kam se to za půl roku posunulo“. Vzniká z karty klienta (*Zprávy → Souhrn
za období*: od, do); potřebuje aspoň dvě měření s hodnotami v období. Dál je
to tatáž stránka se třemi otázkami jako u zprávy z měření – co je hlavní, co má
dělat, komu zpráva půjde – a rozepsaný souhrn čeká v *K vydání*.

Klient a trenér dostanou **krátkou** podobu: to hlavní, co s tím, u každého
klíčového ukazatele kartu s větou „Od prvního měření…“ a grafy vývoje; trenér navíc
hodnoty po měřeních a jak se plnila doporučení. Lékař dostane **podrobnou**:

- **klíčové ukazatele za období**: první a poslední hodnota v období, změna
  a posouzení proti MDC (stejná slova jako u změny proti minule), nejlepší
  hodnota v období, cíl,
- **hodnoty po měřeních** (ukazatel × den), **grafy vývoje** s čarou cíle
  a začátkem sezóny, **cíle**,
- **doporučení v období**: doporučení z vydaných zpráv z měření v období
  a jak se plnila.

Text sestaví šablona (`period.compose`), nebo jazykový model
(`period.compose_report`) z faktů `period.facts` – se stejnou kontrolou čísel jako
u zprávy z měření; pokyny přidávají poznámku, že jde o období.

Vydání, upozornění e‑mailem, otevření v portálu, nová verze i předání
fungují jako u ostatních zpráv; vydaná zpráva drží snímek HTML. Pravidla se
v souhrnu znovu nevyhodnocují – nálezy patří k testovacím dnům.

Které části souhrn má a v jakém pořadí, určuje *Zprávy → Další nastavení → Jak zpráva
vypadá* (druh *Souhrn za období*); u jednoho souhrnu se mění kliknutím přímo v něm
(třeba přidat *3 hlavní zprávy* za období nebo vlastní graf, vyřadit cíle, přepsat větu,
opravit číslo). Podrobně v [zpravy.md](zpravy.md).

## Plnění doporučení z minulé zprávy

Uzavřená smyčka (`apps/reports/followup.py`, model `RecommendationReview`):

1. Při dalším testovacím dni najde aplikace **poslední vydanou zprávu**
   klienta před tímto dnem, která má doporučení (z pravidel v snímku při
   vydání, nebo vlastní text diagnostika).
2. V testovacím dni je karta *Doporučení z minulé zprávy* a krok
   *Doporučení z minula*: u každého doporučení jedním klikem **plnilo se /
   částečně / neplnilo se / nelze říct** a nepovinná poznámka. Posouzení
   patří k tomuto dni; při další zprávě se dá změnit.
3. Nová zpráva z toho dne na to naváže: na stránce zprávy je minulé doporučení
   v nabídce u otázky *Co má dělat?* i s tím, jak se plnilo, takže jde jedním
   zaškrtnutím nechat dál; fakta pro model mají pole `doporuceni_z_minula` (text,
   plnění, poznámka) a podrobná zpráva má tabulku *Plnění doporučení z minulé
   zprávy*. Souhrn za období shrne doporučení všech zpráv v období s plněním.
4. Trenér i klient vidí v portálu u *Doporučení z poslední zprávy*
   pro sebe, jak se plnila (posouzení z pozdějšího dne).

Neposouzené doporučení zůstává „neposouzeno“ – model o něm nic netvrdí.
