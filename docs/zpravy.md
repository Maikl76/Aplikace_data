# Zprávy: kdo čeká, jedna stránka se třemi otázkami, krátká zpráva

Zpráva je hlavní výstup aplikace. Sekce **Zprávy** má tři místa:

| Místo | Co tam je |
|---|---|
| **K vydání** | kdo je změřený a na zprávu ještě čeká – u každého jedno tlačítko |
| **Vydané** | všechny vydané zprávy s hledáním podle jména, kódu nebo čísla |
| **Další nastavení** | jak zpráva vypadá, popisy pro klienta, umělá inteligence, příprava zpráv předem |

K běžnému vydávání stačí první místo.

## K vydání

Seznam se nezakládá ručně, počítá se z dat (`apps/reports/waiting.py`). Čeká:

- **testovací den** s aspoň jednou platnou hodnotou, ke kterému ještě žádná zpráva
  nebyla vydaná – i takový, u kterého koncept nikdo nezaložil,
- rozepsaný **souhrn za období** a **týmová zpráva**,
- **genetika**, u které je výsledek zapsaný a zbývá zprávu vydat (jen účet s přístupem).

Nahoře jsou připravené, pod nimi dny, kterým něco chybí – je napsané co („Složení těla:
chybí 3 hodnoty“) a vydat je jde i tak. Měření starší než 60 dnů jsou sbalená pod
seznamem. Den, ke kterému zpráva nepatří, jde **odložit**; měření zůstane, den je dole
v části *Odložená* a jde vrátit. Z Týmového testování vede odkaz na tentýž seznam
jen pro vybraný den a skupinu.

**Zprávy připravovat samy** (Nastavení → Pracoviště, `Organization.auto_draft`)
znamená jen to, že koncept vznikne hned po vyplnění posledního testu, aby jazykový model
stihl text napsat dřív, než zprávu někdo otevře. Den bez konceptu v seznamu nechybí –
koncept vznikne po kliknutí.

## Stránka zprávy: tři otázky, jedno vydání

1. **Co je hlavní?** Krátký text je připravený z výsledků (šablona nebo model) a jde
   přepsat. Řádek = věta.
2. **Co má dělat?** Nabídka doporučení k zaškrtnutí (`apps/reports/advice.py`), jedno
   i víc, a pole pro vlastní (každé na nový řádek):

   | Odkud | Předvybrané |
   |---|---|
   | pravidla laboratoře | ano; odškrtnutí = úprava zprávy „skryto“ s důvodem *nevybráno na stránce zprávy* |
   | priority z [nároků sportu](naroky-sportu.md) | ano, když mají schválený směr tréninku |
   | návrh AI (na vyžádání) | ne |
   | minulá zpráva, i s tím, jak se doporučení plnilo | ne |

3. **Komu zpráva půjde?** Klient, trenér, lékař – jeden, nebo víc. Klient je zaškrtnutý
   vždy, trenér, když s ním klient výsledky sdílí, lékař jen se souhlasem klienta
   s předáním zprávy.

Vedle je zpráva, jak ji vybraný čtenář dostane. Co se právě píše a zaškrtává, je v ní hned
vidět: po zaškrtnutí doporučení se posune k němu a nová věta zežloutne. **Všechno se ukládá
samo** (nahoře je vidět kdy) a **Zpět o krok** vrátí poslední změnu, i několikrát za sebou.
Tlačítka AI jsou u otázky, které se týkají: *Napsat znovu pomocí AI* pod textem a *Navrhnout
doporučení pomocí AI* pod nabídkou. Na tabletu na výšku zůstává zpráva vidět dole, na
telefonu ji rozbalí tlačítko *Ukázat zprávu*.

**Vydat a další** vydá zprávu všem zaškrtnutým a otevře dalšího v pořadí, *Nechat na
později* vrátí do seznamu. Než se zpráva vydá, stránka se **zeptá**, když neříká, co má
klient dělat, nebo je v textu číslo, které ve výsledcích není; *Vydat přesto* ji vydá i tak.
Účet, který vydávat nesmí, má místo toho *Hotovo, další zpráva* a vidí, kdo vydat smí; kdo
vydávat smí, smí zprávy i připravovat. Účet bez práva zprávy připravovat stránku jen čte.

Méně časté věci jsou pod **Víc možností**: jméno klienta ve zprávě, podrobná zpráva
i pro klienta a trenéra, výběr modelu, *Sestavit text z výsledků bez AI*, návrh částí
zprávy od AI, *Co je ve zprávě upravené*, dřívější znění textu a odložení.

## Jedna práce, tři čtenáři

Koncept je pro jeden testovací den **jeden** (`apps/reports/readers.py`). Text,
doporučení a úpravy jsou společné, liší se podoba. Při vydání dostane každý čtenář svou
zprávu s vlastním číslem, PDF a živou verzí – buď všichni, nebo nikdo (jedna transakce).
Kdo už z téhož dne platnou zprávu má, dostane novou verzi; dvě různé platné zprávy
z jednoho měření pro jednoho čtenáře nevzniknou.

**V společném textu nesmí být genetika**, protože ho čte i trenér. Šablona ani model
fakta o genetice nedostanou, a když ji napíše člověk a je zaškrtnutý trenér, zpráva se
nevydá a řekne, které slovo vadí. Souvislost s genetikou mají klient a lékař ve vlastní
části zprávy.

Koncepty z doby, kdy se psalo pro každého čtenáře zvlášť, převede stránka při prvním
otevření na dnešní podobu (`services.renew_old_draft`): text z výsledků zkrátí, ručně psaný
nechá být a dřívější znění uloží do historie. Další koncepty z téhož dne ukáže a vydáním
je nahradí. Vydaných zpráv se to netýká.

## Krátká a podrobná zpráva

| Čtenář | Co dostane |
|---|---|
| **klient** | jednu až dvě strany: *To hlavní*, *Co s tím*, klíčové výsledky jako karty s větami (co číslo znamená, je to hodně nebo málo, je změna skutečná), kdy přijít příště. Ve svém účtu si rozklikne všechny naměřené hodnoty |
| **trenér** | totéž a navíc hodnoty v tabulce (i strany) a tabulku prahů u testu se zónami |
| **lékař** | podrobnou zprávu: všechny tabulky, grafy, nálezy, doporučení a očíslované zdroje |

Souhrn za období je stejný: klient karty s větou „Od prvního měření…“ a grafy, trenér
navíc hodnoty po měřeních a plnění doporučení, lékař podrobné tabulky.

Volba **Podrobná zpráva i pro klienta a trenéra** (Víc možností) dá oběma dřívější
dlouhou podobu s kapitolami. Krátká zpráva kapitoly nečísluje.

Test, který nemá žádný klíčový ukazatel, ukáže krátká zpráva celý. Nález, na který se
nedoporučuje nic, nebo doporučení nevydané kvůli zdravotnímu omezení se v krátké zprávě
neztratí – jsou v části *Co s tím*, pokud je neříká už text.

## Oprava, stažení a smazání

- **Vydaná zpráva se nemění.** *Připravit novou verzi* na její stránce převezme text,
  doporučení, úpravy i čtenáře; vydáním se původní zpráva označí jako nahrazená.
  Stejně se přidává další čtenář. *Zahodit rozepsanou opravu* (Víc možností) ji smaže
  a vydaná zpráva platí dál.
- **Stáhnout z oběhu** (s důvodem; účet, který smí vydávat): klient ani trenér zprávu už
  neuvidí, v laboratoři zůstane v archivu.
- **Odložit měření** smaže rozepsaný koncept a den vyřadí z K vydání
  (`TestSession.draft_deleted`). Číslo smazaného konceptu se už nepoužije.

## Části zprávy

Zpráva se skládá z částí (v kódu *bloky*, jejich výběr a pořadí je *skladba*). Co
v ní je, určuje **Jak zpráva vypadá** (viz níže); u jedné zprávy se to mění přímo v ní,
kliknutím na nadpis části. Zpráva z testovacího dne může mít tyto části:

| Část | Co ukazuje | Volby |
|---|---|---|
| **Hlavička** (vždy první) | číslo zprávy, klient, sport, věk v den měření, datum, podmínky dne | podmínky dne, stručně na jeden řádek |
| **Co klient absolvoval a co dostává** (vždy; jen den s [produkty](produkty.md#zprávy-podle-produktů)) | za každý produkt dne název, co klient absolvoval a co dostává; modul s poznámkou, ke kterému produktu patří | – |
| **To hlavní** (krátká zpráva) | text z otázky Co je hlavní? | – |
| **Co s tím** (krátká zpráva) | vybraná doporučení a vlastní text, nález bez doporučení | – |
| **Co jsme naměřili** (krátká zpráva) | klíčové výsledky jako karty s větami (ukazatel měřený ve víc režimech a rychlostech má jednu kartu – kombinaci, o které zpráva mluví, jinak první) a výsledky, na kterých stojí silná stránka nebo rezerva; v účtu klienta pod nimi všechny hodnoty | nejvýš karet |
| **Hodnoty v tabulce** (krátká zpráva pro trenéra) | klíčové ukazatele na jednom místě i se stranami | – |
| **Co příště** (krátká zpráva) | kdy přijít na další testování a kde klient najde výsledky | – |
| **Souhrn** (podrobná) | týž text jako To hlavní, jako první kapitola | – |
| **Co to znamená pro váš sport** (povinné, jen když sport má schválené nároky) | silné stránky, rezervy, priority na další období a co ověřit příště – podle [nároků sportu](naroky-sportu.md) | tabulka schopností; srovnat s klienty pracoviště tam, kde chybí cílové pásmo i norma |
| **Výsledky testů** | tabulky všech testů: hodnota, minule, změna proti MDC, norma | jen klíčové ukazatele, co ukazatele znamenají, vysvětlivky |
| **Vývoj v čase** | srovnání s výchozím měřením, začátkem sezóny, osobním maximem a za 12 měsíců; cíle; grafy | tabulka, cíle, grafy, nejvýš N grafů |
| **Postava a stranové rozdíly** | postava (změny, strany, složení těla), graf a tabulka asymetrií | postava, graf, tabulka |
| **Nálezy** (povinné) | nálezy z pravidel a nálezy bez doporučení | – |
| **Souvislosti mezi metodikami** (povinné, jen když nějaké jsou) | nálezy pravidel, která spojují víc metodik (spiroergometrie, síla, dotazník, genotyp): co se sešlo (metodika, test, ukazatel, hodnota, datum), co z toho plyne, další krok, zdroje; souvislost s genetikou jen pro klienta a lékaře se souhlasem a vydanou genetickou zprávou – viz [pravidla](pravidla.md#souvislosti-mezi-metodikami) | – |
| **Doporučení** (povinné) | doporučení z pravidel, komentář diagnostika, plnění minulých doporučení | plnění minulých doporučení |
| **Souvislost s genetickým vyšetřením** | jen s vydanou genetickou zprávou a souhlasem | – |
| **Citované zdroje** (vždy; jen zpráva pro lékaře) | články, o které se opírají nálezy a souhrn; omezení přenositelnosti. Zpráva pro klienta a trenéra zdroje neuvádí – ani čísla [n] v textu | – |
| **Doložka** (vždy poslední) | posouzení kontraindikací lékařem, kdo zprávu vydal | – |

Podrobná zpráva kapitoly čísluje – vypnutá část číslo nezabere. *Souvislosti mezi
metodikami* se zařadí samy za Nálezy a ve zprávě se ukážou, jen když nějaká souvislost
je. Stejně tak *Co klient absolvoval a co dostává* – hned za hlavičku a jen u dne
s produkty. Měřilo-li se víc produktů, jsou výsledky po kapitolách za produkt.

**Povinné části.** Nálezy a doporučení z pravidel, souvislosti, nároky sportu a zóny má
každá podoba zprávy; vyřadit je jde jen u jedné zprávy a že, kdo a kdy to udělal, zapíše
aplikace. V krátké zprávě je zastupují *To hlavní* a *Co s tím* (`BlockType.covers`),
jejich obsah se tedy neztratí.

### Další části, které jde přidat

| Část | Co ukazuje | Volby |
|---|---|---|
| **3 hlavní zprávy** | nejdůležitější věci na začátek: nález z pravidel (vysoká a střední závažnost), skutečné zlepšení a zhoršení (nad MDC), splněný cíl, osobní maximum, stranový rozdíl nad tolerancí; každý ukazatel nejvýš jednou; bez změn „výsledky jsou stabilní“ | kolik zpráv (1–5) |
| **Profil klienta** | paprskový graf klíčových ukazatelů v percentilech normy (z percentilů zdroje, jinak přibližně z průměru a SD) nebo ve čtvrtinách skupiny; vně = lepší, u „čím méně, tím lépe“ obráceně; ukazatele bez směru v profilu nejsou; při méně než 3 ukazatelích pruhy | srovnat s normou / se skupinou |
| **Vlastní graf** (víckrát) | ukazatele, typ grafu a srovnání vybere metodik: vývoj v čase, sloupce (dnes, minule, výchozí, maximum), profil, dva ukazatele proti sobě (bod = testovací den) | nadpis, typ, ukazatele (nabídnou se změřené), srovnání, vlastní popisek |
| **Připravenost a dotazníky** | semafor připravenosti dne (s vysvětlením, že nejde o diagnózu) a odpovědi v dotaznících za celý den za poslední testovací dny | semafor, dotazníky, kolik dnů |
| **Postavení ve skupině** | interní reference: prostřední polovina skupiny (P25–P75), medián, počet klientů a kde leží klient – **jen souhrn skupiny, nikdy jednotlivci**; skupina menší než minimum pracoviště se nepočítá | – |
| **Kvalita měření** | počet pokusů, neplatné pokusy a rozptyl pokusů (variační koeficient) u klíčových ukazatelů; ▲ nad obvyklou hranicí | – |
| **Akční plán** | termín dalšího testování, na co se zaměřit (zhoršení nad MDC, pod pásmem normy, stranový rozdíl, nesplněné cíle), odkaz na kapitolu s doporučeními, plnění minulých doporučení. Doporučení sám nevypisuje – vyřazená doporučení tak zůstanou vyřazená | termín (bez, 4–12 týdnů), zaměření, minulá doporučení |
| **Jak testy probíhají** | věty z Popisů pro klienta u testů dne | – |
| **Živá verze (QR kód)** | QR kód a adresa zprávy v portálu – jen zpráva pro klienta a trenéra a jen s veřejnou adresou aplikace (`PUBLIC_BASE_URL`) | – |
| **Vlastní text** (víckrát) | odstavec s vlastním nadpisem | nadpis, text |

Část, která v dané zprávě nemá data (třeba testy bez popisu, vypnuté interní
reference, zpráva pro lékaře u QR), se ve zprávě neukáže; proč, je v okénku *Přidat → Další
část → Které části teď nemají co ukázat*.

### Souhrn za období

Souhrn za období (víc testovacích dnů) se skládá stejně. Krátký má *To hlavní*, *Co
s tím*, *Výsledky za období* (karty) a grafy vývoje; podrobný tyto části:

| Část | Co ukazuje | Volby |
|---|---|---|
| **Hlavička** (vždy první) | číslo zprávy, klient, sport, věk na konci období, období, dny měření, testy | stručně na jeden řádek |
| **Souhrn** | text o vývoji za období (model nebo šablona) | – |
| **Klíčové ukazatele za období** | první a poslední hodnota, změna proti MDC, nejlepší v období, cíl | co ukazatele znamenají, vysvětlivky |
| **Hodnoty po měřeních** | tabulka ukazatel × testovací den | – |
| **Vývoj v období** | grafy klíčových ukazatelů s body jen z období | nejvýš N grafů, věta ke grafům |
| **Cíle** | cíle klienta (bez cílů se blok neukáže) | – |
| **Doporučení v období** (povinné) | doporučení z vydaných zpráv v období, jak se plnila, komentář diagnostika | – |
| **3 hlavní zprávy** | skutečná zlepšení a zhoršení od prvního k poslednímu měření (nad MDC) a splněné cíle; bez změn „výsledky za období jsou stabilní“ | kolik zpráv |
| **Vlastní graf** | vývoj v období nebo dva ukazatele proti sobě (sloupce a profil patří ke dni měření) | jako u zprávy z měření |
| **Vlastní text**, **Doložka** (vždy poslední) | jako u zprávy z měření | |

Model i šablona dostanou fakta jen z částí, které v souhrnu jsou (bez vyřazených cílů
a doporučení, bez částí s ukazateli ani klíčové ukazatele).

### Co dostane jazykový model

Model píše **jeden krátký text pro všechny čtenáře** (To hlavní): 3 až 6 vět, nikoho
neoslovuje, neodkazuje na studie a doporučení do něj nepíše – ta má zpráva zvlášť. Fakta
dostane jen z částí, které ve zprávě jsou: o vyřazeném nálezu, vývoji, cíli nebo asymetrii
nic neví a kontrola čísel číslo z vyřazené části do textu nepustí. Krátká zpráva má
fakta stejná jako podrobná, přepnutím podoby text nezestárne.

Pokyny jsou v `apps/reports/prompts.py`: pevná pravidla (v aplikaci je změnit nejde)
a styl, který správce upraví ve *Zprávy → Další nastavení → Umělá inteligence → Pokyny
pro model* – jedny pokyny pro text, jedny pro návrh doporučení. Pokyny z doby, kdy měl
každý čtenář svůj text, se nepoužívají; stránka je ukáže, aby z nich šlo kopírovat. Jako
**vzor** slouží jen krátké texty vydaných zpráv (do 130 slov).

Zpráva je hned s textem ze šablony; model píše na pozadí a jeho znění se vloží, jen když
do textu mezitím nikdo nepsal. Vydat jde i během psaní – vydá se text, který je vidět.

**Souvislosti mezi metodikami** dostane model zvlášť (`souvislosti`): co se sešlo,
schválený text (co z toho plyne) a další krok. Souvislost s genetikou ani genotyp
nedostane nikdy – text čte i trenér.

**Co výsledky znamenají pro sport** dostane model jako `profil_sportu` (jen
u sportu se schválenými nároky): schopnosti s důležitostí, postavením
a ukazateli, proč na nich ve sportu záleží, směr tréninku ze schválených
poznatků z článků a pořadí priorit. Tady model **smí vykládat** – říct, co
je silná stránka a kde rezerva a co z toho plyne; čísla dál hlídá kontrola
čísel a dávkování psát nesmí – cíl a plán do *Co s tím* skládá aplikace, ne model.
Podrobně v [naroky-sportu.md](naroky-sportu.md).

**Zdroje.** Odkazy `[n]` a seznam zdrojů má jen zpráva pro lékaře, a to u nálezů
a doporučení. Model články dostane jako podklad, odkazy mu pokyn zakazuje, a kdyby je
přesto napsal, aplikace je z textu odstraní.

**Text ze starších výsledků.** Aplikace si u textu pamatuje, z jakých faktů a částí
zprávy vznikl. Když se potom změní hodnoty, nálezy, úpravy nebo části tak, že by model
dostal jiná fakta, stránka zprávy napíše „Od napsání textu se změnily výsledky“ (nebo
„části zprávy“) a nabídne ho **sestavit znovu**. Dosavadní text zůstane v historii.
Upozornění zmizí i tehdy, když text člověk sám upraví a uloží. Vydat jde i s ním.

## Úprava přímo ve zprávě

Klikne se na to, co má být jinak, a **okénko se otevře na tom místě**. Každé má *Zpět beze
změny*. Funguje to stejně ve zprávě pro klienta, trenéra i lékaře, v souhrnu za období
a v týmové zprávě. Úprava platí na obrazovce, v tisku, v PDF i v portálu a **jen v téhle
zprávě**.

| Klik na | Co okénko umí |
|---|---|
| **větu, nadpis, doporučení, nález, popis** | přepsat, vyřadit, vrátit původní znění |
| **číslo** | opravit pokus (nebo ho označit jako neplatný) s důvodem; opraví se u měření, zpráva, grafy i karta klienta se přepočtou. U dopočítaného čísla řekne, z čeho je, a nabídne opravit to; u souhrnu za období se zeptá, které měření |
| **nadpis části** | přejmenovat, posunout výš nebo níž, vyřadit, vybrat, co v ní ukázat |
| **graf** | vyřadit; texty kolem něj se přepisují jako každá věta |
| **záhlaví sloupce** | přejmenovat, vyřadit celý sloupec (ve všech tabulkách téhle části) |
| **+ přidat sem text nebo graf** | vlastní text, vlastní graf, nebo další část, která má co ukázat |
| **název výsledku, testu, řádku** | přejmenovat, nebo vyřadit celý |

Přepsat nejde jméno, sport a věk (opraví se na kartě klienta), závěrečná věta o posouzení
lékařem, citované zdroje a texty o genech ze schválených karet. Okénko řekne, kde se to mění.

**Pro koho.** Změna textu a části platí pro všechny čtenáře, kteří ji ve zprávě mají; jen pro
jednoho ji udělá zaškrtnutí *Jen ve zprávě pro…* (společná úprava později nahradí i ji). Pořadí
částí a vlastní texty a grafy má každý čtenář svoje. Má-li některý čtenář jinak napsané *To
hlavní*, stránka to u textu napíše a nabídne *Dát jí stejný*.

**Kdy úprava platí.** Dokud se nezmění, co říká aplikace: když oprava hodnoty změní číslo
v nálezu (nebo metodik změní popis v katalogu), zpráva ukáže nové znění a úprava je v seznamu
označená, že se neprojeví. Stará čísla se do zprávy nedostanou. **Nová verze** zprávy úpravy
převezme a uplatní tam, kde původní znění sedí.

**Co zapíše aplikace.** Důvod se píše jen u opravy naměřeného čísla. Kdo, kdy a co změnil
i s původním zněním je v auditu, ve *Víc možností → Co je ve zprávě upravené* (každou věc tam
jde vrátit), u vydané zprávy ve *Víc o téhle zprávě* a ve strojově čitelné příloze
(`upravy`). Ve zprávě je jen poznámka v patičce („Části zprávy upravil diagnostik“). Vydání
stav úprav zmrazí; vydaná zpráva se nemění.

### Vyřadit ze zprávy

Vyřazuje se **křížkem ×**, který má každá část, výsledek, test, graf, řádek tabulky
a rozklikávací tabulka (v tabulkách se ukáže pod myší, na tabletu je vidět pořád), a tlačítkem
*Vyřadit…* v každém okénku. Platí jedno pravidlo: **co člověk vyřadí, zmizí, nic jiného se
místo toho neukáže a nic dalšího nezmizí.**

| Co | Odkud zmizí |
|---|---|
| **výsledek** (ukazatel, nebo jedno jeho měření: strana, režim, rychlost) | z celé zprávy: karty, tabulky, grafy, postava i podklady pro text |
| **test** | totéž pro všechno, co se ten den měřilo jen v něm |
| **část** | celá; povinný obsah se nedoplní jinou částí (*Co s tím* nenahradí *Nálezy* a *Doporučení*) |
| **graf, řádek, sloupec, rozklikávací tabulka, věta** | jen odsud |
| **klient, ukazatel** v týmové zprávě | z celé zprávy i z počtů v textu |

- **Místo se neuvolní.** Ukazuje-li zpráva nejvýš 12 karet nebo 4 grafy, další v pořadí se
  místo vyřazeného neobjeví. Test, jehož jediný klíčový výsledek je vyřazený, neukáže ostatní.
- **Text jde s výsledky.** *To hlavní*, které složila aplikace a nikdo do něj nesáhl, se po
  vyřazení, vrácení i opravě čísla složí znovu. Text člověka a od AI zůstane a stránka u něj
  řekne, že je starší. Zmiňuje-li zpráva vyřazený výsledek dál (nález, napsaná věta), hláška
  nabídne *Ukázat, kde je ještě zmíněný*.
- **Obecná věta jen když platí.** „Výsledky jsou stabilní“, „klíčové výsledky zůstaly na úrovni
  minulého měření“, „žádný výsledek nepřekročil hranice“ nebo „nikdo z týmu se nezhoršil“ zpráva
  napíše, jen když to platí i s tím, co někdo vyřadil. Jinak nezměněné výsledky jen vyjmenuje
  a část, ve které nic nezbylo, se neukáže. Vyřazený ukazatel z nikoho neudělá „v období
  neměřeného“ a nezmění barvu semaforu připravenosti, jen se v něm nejmenuje.
- **Vrátit** jde z hlášky nad zprávou, z řádku *Vyřazeno* na místě (čtenář ho nevidí), krokem
  zpět i ze seznamu ve *Víc možností*.
- **Křížek platí pro všechny čtenáře**; hláška nabídne *Vyřadit jen klientovi* (trenérovi,
  lékaři) a ostatním to vrátí.
- **Vyřazená doporučení** stránka připomene u otázky *Co má dělat?* a zeptá se před vydáním.
- **Schopnost v nárocích sportu**, která se měřila a její výsledek někdo vyřadil, ve zprávě
  není. Nenapíše se u ní „tentokrát bez měření“.
- Vyřadit nejde, kdo a kdy se měřil, doložka a citované zdroje; poslední klient týmové zprávy.

Pojistky:

- **Hlavička** je vždy první, **doložka** vždy poslední, **citované zdroje** vždy, když
  zpráva cituje. Vyřadit ani posunout je nejde.
- **Chybné číslo se neopravuje formulací.** Oprava z okénka je táž jako v zadávání: bez
  důvodu se neuloží, neobvyklá hodnota se nepočítá, dokud ji někdo nepotvrdí, a do auditu jde
  *původně → nově*. Hodnota, kterou nikdo nezměnil, si nechá plnou přesnost. Smí to jen účet,
  který zadává měření; ostatním okénko řekne, kdo.
- **Číslo v přepsané větě**, které ve výsledcích není, stránka ohlásí hned a před vydáním se
  na něj zeptá (neblokuje). U doporučení se čísla nehlídají, dávky ve výsledcích být nemají.
- **Genetika u trenéra a nepřípustné výroky** se hlídají i v přepsaných větách, vlastních
  textech, nadpisech a větách u grafů – taková zpráva se nevydá. Znění souvislosti s genetikou
  s nepřípustným výrokem se ani neuloží.
- Vyřazený nález nevydá ani své doporučení (pokud stejné nevydá jiný nález) a jeho články se
  necitují. O vyřazeném model nic nenapíše. Když vyřazené nálezy dál zmiňuje text, stránka upozorní.
- Po opravě hodnoty si koncept nálezy přepočte sám. Vydané zprávy se nemění, opravu do nich
  dostane nová verze.

Zprávu upravuje, kdo smí zprávy připravovat (oprávnění *připravovat zprávy*).

## Uložené texty

Vlastní text, který se hodí i jinde, jde uložit a příště vložit. Všude stejně: odkaz *Uložit
pro další zprávy* a výběr *Vložit uložený text*.

| Kde | Co se uloží |
|---|---|
| *Vlastní doporučení* vlevo (i u souhrnu za období), *Co má tým dělat?* | doporučení; vloží se jen řádky, které v poli ještě nejsou |
| *+ přidat sem text nebo graf → Vlastní text*, a klik na hotový vlastní text ve zprávě | text i s nadpisem části |
| *Slovo z laboratoře* v genetické zprávě | zvlášť, do běžných zpráv se nenabízí (čte je i trenér) |

Vložením se text do zprávy **opíše**: dá se hned upravit a pozdější změna uloženého textu už
napsané zprávy nemění. Texty vidí celé pracoviště, v nabídce jsou napřed vlastní. Mění a maže
je ten, kdo je uložil, a správce – v *Zprávy → Další nastavení → Uložené texty*, kde jde text
i přidat. Jdou s *Přenosem nastavení* do jiné instalace (bez autora).

Uložený text se použije u jiných lidí, proto v něm **nesmí být jméno ani kód klienta**. Při
ukládání ze zprávy je aplikace pozná (i skloňované; u týmové zprávy celý tým) a text odmítne,
na číslo z výsledků klienta upozorní. V přehledu neví, o koho jde, a jen to u pole připomene.
Účtu, který jména nevidí, o jménu nic neřekne – jinak by ho šlo uhodnout.

Text, který má být v každé zprávě, patří do její podoby (*Jak zpráva vypadá*).

## Návrh částí od umělé inteligence a věty pod grafy

*Víc možností → Navrhnout části zprávy pomocí AI* (jen se zapnutým jazykovým modelem
a u rozepsané zprávy). Model projde fakta o klientovi – všechna, jako by ve
zprávě byly všechny bloky – knihovnu bloků s volbami, změřené ukazatele
a dosavadní části a navrhne:

- **bloky v pořadí a jejich nastavení** – u každého bloku jednou větou
  **proč** (podle výsledků a čtenáře), u vynechaných bloků proč je vynechává,
  a v jedné až dvou větách, na co je zpráva zaměřená;
- **větu ke grafu** u bloků s grafem: co je na grafu pro čtenáře
  nejdůležitější. U profilu, postavení ve skupině a vlastního grafu stojí pod
  grafem, u vývoje a postavy (víc grafů) nad grafy jako úvodní věta bloku.

Návrh běží na pozadí jako psaní textu (stránku jde zavřít) a **zprávu nemění**.
Stránka ukáže navržené části s důvody, co návrh **přidá**, co **jinak nastaví** a co
**vynechá**; **Použít návrh** nahradí části zprávy (dál se upravují jako jindy a jde to
vrátit krokem zpět), **Zahodit** je nechá, jak byly. Žádost, použití i zahození jsou v auditu.

Aplikace návrh před ukázáním zkontroluje – model nic nerozhoduje sám:

- jen **bloky a volby z knihovny** s povolenými hodnotami (neznámý blok
  zahodí, číslo mimo rozsah ořízne, neznámou hodnotu nahradí výchozí);
  vlastní texty metodika model nepíše a návrh je ponechá;
- **povinné části zůstanou** – nálezy a doporučení z pravidel vyřadit nesmí
  (to smí jen člověk); chybějící povinný blok doplní;
  volitelný blok, který v této zprávě nemá obsah, do návrhu nepustí;
- ukazatele vlastního grafu **jen ze změřených ukazatelů** klienta;
- **věty pod grafy jen s čísly z výsledků** (fakta zprávy a data bloku) –
  stejná kontrola čísel jako u souhrnu. Model dostane jednu šanci větu
  opravit; pak se věta zahodí. Co aplikace v návrhu opravila, je vidět pod
  návrhem („Co aplikace v návrhu opravila“).

Větu jde přepsat kliknutím a u vlastního grafu napsat i ručně. Když obsahuje číslo, které ve
výsledcích není, stránka po uložení upozorní.
Věta je v tiskové zprávě, v PDF i v živé verzi.

## Jak zpráva vypadá

**Zprávy → Další nastavení → Jak zpráva vypadá**: podoba pro klienta, trenéra a lékaře,
zvlášť pro zprávu z testovacího dne a pro souhrn za období, a podoba týmové zprávy.
U každé je napsané, co platí, a jedno tlačítko *Upravit*. Vlastní podoba pro sport nebo
produkt se zakládá jen tehdy, když má být jiná než ostatní; na stránce jsou vypsané
jen ty, které existují. Nová zpráva vznikne podle nejkonkrétnější:

1. podoba produktu, který se v den měřil (jen zpráva z testovacího dne; u víc
   produktů první v pořadí, který ji má),
2. jinak podoba sportu klienta pro daného čtenáře,
3. jinak vlastní podoba pracoviště pro čtenáře,
4. jinak výchozí (krátká pro klienta a trenéra, podrobná pro lékaře).

**Víc produktů v jednom dni = jedna společná zpráva.** Začíná tím, co klient
absolvoval a co dostává (za každý produkt), a výsledky testů jsou po
kapitolách za produkt v pořadí produktů (test ve více produktech jen pod
prvním); testy mimo produkty jsou na konci pod *Další testy*. S jedním
produktem jsou výsledky bez kapitol.

U zprávy je vidět, podle čeho vznikla („podoba Florbal – pro trenéra (upraveno
u zprávy)“). V kódu se podobě říká šablona (`ReportTemplate`).

- **Kdo:** podobu produktu upravuje metodik produktu (*nastavení testů* a produkt
  v rozsahu účtu) nebo správce; podobu sportu metodik toho sportu (*nastavení sportů*
  a sport v rozsahu účtu), společnou správce nebo účet se všemi sporty – stejně jako
  pravidla a normy. Ostatní jen čtou.
- **Začít z hotové podoby:** krátká pro klienta, krátká pro trenéra, podrobná a pro
  lékaře (nálezy a doporučení napřed, kvalita měření, podrobné tabulky); u souhrnu za
  období stejně, u týmové zprávy úplná a stručná.
- Podoba pro všechny zprávy **nálezy ani doporučení z pravidel vyřadit nesmí** – to jde
  jen u konkrétní zprávy.
- **Náhled** ukáže poslední testovací den sportu (u podoby produktu poslední den
  s produktem), u souhrnu za období posledních 12 měsíců do něj.
- **Zrušit vlastní podobu:** nové zprávy pak vzniknou podle té méně konkrétní nebo
  výchozí. Změna ani zrušení už vzniklé zprávy nemění.
- Vlastní podoby se **přenášejí s nastavením** (Nastavení → Přenos) – kdo upravil, jen
  celé jméno; podoba produktu s kódem produktu (`produkt`). Smazání sportu smaže i jeho
  podoby (stránka to řekne předem).

## Živá verze v portálu

Klient a trenér zprávu v portálu otevřou jako **živou verzi** – stránku pro telefon ze
stejných částí a ve stejném pořadí jako tisková zpráva. Krátká má *To hlavní*, *Co
s tím* a karty výsledků s větami a malou křivkou vývoje (od tří měření), pod nimi
rozklikávací **Všechny naměřené hodnoty**. Podrobná:

- **karty klíčových ukazatelů** místo širokých tabulek: hodnota, změna proti
  minule a u ní **„šum, nebo skutečná změna“** – proužek se šedým pásmem
  chyby měření (±MDC pro klienta) a bodem změny. ↑ zlepšení, ↓ zhoršení,
  ↕ skutečný posun u ukazatele bez směru, ≈ v pásmu chyby měření, ? změnu
  nelze posoudit (u ukazatele není určená chyba měření – karta vysvětlí proč);
- **„Co to znamená“** na dotek – věta z Popisů pro klienta a vysvětlení
  šedého pásma;
- **interaktivní grafy vývoje** (stejné jako na kartě klienta: cíl,
  začátek sezóny, výchozí měření, světlý i tmavý režim);
- úplné tabulky, citované zdroje a podmínky dne **sbalené** pod odkazem;
  bloky bez vlastní webové podoby se ukážou v tiskové podobě v kartě,
  QR kód v živé verzi není (patří na papír).

Živá verze se **vykreslí a zmrazí při vydání** stejně jako tisková podoba
(`Report.rendered_web`) – pozdější oprava dat, pravidel ani knihovny ji
nezmění. Nad zprávou je tlačítko **Tisková podoba** (a **PDF**, má-li zpráva
soubor PDF). Zpráva vydaná dřív (bez živé verze) se v portálu otevře jako
dřív – tisková podoba; z dnešních dat se nepřepočítává.

Na stránce zprávy je živá verze vidět vedle textů – u rozepsané, jak bude vypadat (po
vydání se zmrazí), u vydané zmrazená. Souhrn za období má živou verzi také (hlavička s obdobím,
interaktivní grafy vývoje v období, ostatní bloky v tiskové podobě v kartě).
Zpráva pro lékaře živou verzi nemá (do portálu nejde), genetická zpráva také ne.

## Tisk a PDF

Tisková podoba je dokument A4. Když se otevře v prohlížeči – v aplikaci odkazem
**Otevřít k tisku**, v portálu **Tisková podoba** – má nahoře
lištu **Zpět** a **Vytisknout nebo uložit jako PDF**. Tlačítko otevře okno
tisku prohlížeče; tam se zvolí tiskárna, nebo „Uložit jako PDF“. Lišta se
netiskne. Na telefonu se dokument přizpůsobí šířce a široké tabulky se
posouvají do strany.

**Soubor PDF ke stažení** vzniká při vydání jen tam, kde je nainstalovaná
knihovna WeasyPrint. Ve zkušebním provozu na PythonAnywhere a ve výchozí
instalaci na počítači laboratoře není – zpráva je i tak úplná (živá verze,
tisková podoba) a PDF si každý uloží z okna tisku. Kde knihovna je, objeví se
u vydané zprávy *stáhnout PDF* a v portálu tlačítko **PDF**.

## Týmová zpráva pro trenéra

Zpráva o **skupině za období pro jednoho trenéra**. Zakládá se v **Týmovém
přehledu** (karta *Týmová zpráva pro trenéra*: trenér, od, do – nabídnou se
trenéři, se kterými ze skupiny někdo sdílí). Skupina = balíček pro sport
(sport a kategorie), zpráva má vlastní řadu čísel (TZ-rok-číslo).

- **Jen klienti, kteří s trenérem výsledky sdílejí** (stejně jako jeho
  portál). Kdo sdílení ukončí, z konceptu do vydání vypadne; vydanou zprávu
  pak trenér už neotevře (zmizí mu ze seznamu) – laboratoř může vydat novou.
- **Bloky:** hlavička (skupina, trenér, období, počty, testy), 3 hlavní zprávy
  týmu (u kolika klientů je u ukazatele skutečné zlepšení / zhoršení nad
  MDC, kolik v období chybělo), souhrn, **co má tým dělat** (vzkaz trenérovi ze stránky
  zprávy; bez vzkazu se neukáže), **přehled týmu** (klienti × klíčové
  ukazatele: poslední hodnota do konce období, změna proti minulému měření
  s posouzením proti MDC, podbarvení podle postavení v týmu), **rozložení
  týmu** (tečka = klient, medián, prostřední polovina – bez jmen), **na koho
  se zaměřit** (skutečné zhoršení, kdo v období chyběl), **další testování**
  (termíny), vlastní text a doložka. Ukazatel, který ve skupině nikdo nemá
  změřený, v tabulce není. Části a podoba (*Týmová zpráva pro trenéra*; hotové podoby
  Úplná a Stručně) jako u ostatních zpráv.
- **Stránka** má tentýž tvar jako u zprávy klienta: *Co je hlavní?* (text sestaví
  šablona jen z počtů, bez jmen a kódů, s kontrolou čísel), *Co má tým dělat?* (vlastní
  slova) a *Vydat trenérovi*; tlačítko napřed uloží, co je napsané.
- **Jména:** zpráva ukládá jen kódy. Jména se doplní až při zobrazení podle
  toho, kdo čte – trenér vidí jména svých sdílených klientů, v laboratoři
  podle oprávnění *jména*, jinak kódy. Do zmrazených dat se jméno nedostane.
- **Vydání** (oprávnění *vydávat zprávy*) zmrazí data – pozdější oprava hodnot
  zprávu nezmění; trenérovi odejde e‑mail jen s odkazem (bez jmen a výsledků).
  V portálu trenéra jsou *Týmové zprávy* nad přehledy skupin; otevře se živá
  verze pro telefon, tisková podoba na odkaz. Vydanou omylem jde **stáhnout
  z oběhu** s důvodem, rozepsanou smazat (číslo se už nepoužije).
- Rozepsané týmové zprávy jsou v **K vydání**, vydané ve **Vydaných**.

## Pro programátora

Slovník: část zprávy = *blok*, výběr a pořadí částí = *skladba* (`composition`), podoba pro
všechny zprávy = *šablona* (`ReportTemplate`), rozepsaná zpráva = *koncept* (`draft`).
Uložené hodnoty čtenářů zůstaly `sportovec` / `trener` / `lekar` (`Audience`), v textech je
*klient*.

- **Tři místa a stránka zprávy** `apps/reports/edit_views.py`: `waiting_list`, `archive`,
  `more`, `edit` (stránka se třemi otázkami), `report_release` (uloží formulář, zeptá se,
  vydá a otevře dalšího), `questions` (na co se zeptá), `postpone` / `bring_back` /
  `postpone_older`. Formulář ukládá `save_form` – stejně pro *Uložit*, *Vydat* i pro
  tlačítka, která jen něco udělají (napsat znovu, navrhnout), takže se text neztratí.
- **Kdo čeká** `apps/reports/waiting.py`: `items(user, day=, group=, older=)` vrací `Item`
  (den, období, genetika, tým) v pořadí na stránce, `after(user, klíč)` pořadí pro *Vydat
  a další*, `count` pro nástěnku a denní postup, `postponed` odložené dny. Nic se
  neukládá, počítá se z dat a z rozsahu účtu.
- **Čtenáři** `apps/reports/readers.py`: `default` / `chosen` / `options` (kdo jde
  zaškrtnout a proč ne), `variant` (zpráva, jak ji dostane čtenář – neuložená kopie pro
  náhled), `composition`, `set_detailed`, `problems` (souhlas, genetika v textu pro
  trenéra), `release` (všem v jedné transakci; další čtenáři vzniknou kopií konceptu,
  dřívější platná zpráva téhož čtenáře se nahradí, ostatní koncepty z téhož dne zmizí).
  Pole `Report.readers`, `Report.reader_compositions` (`{čtenář: {skladba, podle}}` –
  jen když se liší od výchozí).
- **Doporučení** `apps/reports/advice.py`: `offers` (nabídka s klíčem a zdrojem), `save`
  (výběr; odškrtnuté pravidlo se uloží jako úprava `skryt` s důvodem
  `adjust.NOT_CHOSEN`), `own_lines`, `is_empty` (zpráva neříká, co dělat). Pole
  `Report.advice` (`null` = zatím nikdo nevybíral, platí předvolby)
  a `Report.advice_offer` (návrh modelu).
- **Krátká podoba** `blocks.SHORT` podle druhu a čtenáře, `blocks.is_short`; části
  `hlavni`, `co_s_tim`, `vysledky_karty`, `klicove_tabulka`, `priste`. Které povinné
  části zastupují, říká `BlockType.covers` (`blocks.covered_by`). Data karet
  `block_data.key_results`, věty `apps/reports/sentences.py`. Zprávy vydané dřív mají
  skladbu uloženou, nebo `null` = podrobná `DEFAULTS`.
- **Migrace** `0024_jedna_prace_pro_ctenare` přidá pole výše a rozepsaným zprávám smaže
  otisk textu; na krátkou podobu je převede až `services.renew_old_draft` při prvním
  otevření. Na vydané zprávy nesahá.
- **Stránka se ukládá jednou adresou** `apps/reports/edit_api.py` (`report_edit`,
  `team_report_edit`): POST `akce` = jedna úprava, odpověď je stav stránky; GET `okno` =
  okénko s daty ze serveru (číslo, část, přidání). Skript `static/js/zprava.js` (náhled
  v rámečku `report_preview?ramec=1&pro=&zive=1&upravy=1`, okénka, posun a zvýraznění),
  styl okének `static/css/zprava-uprava.css` – načítá ho jen náhled k úpravám.
- **Úpravy textů** se vážou na vykreslenou zprávu (`apps/reports/markup.py`): modul v ní najde
  souvislé texty a každému dá klíč *část | kotva | otisk původního znění*. Šablona značí jen
  to, co má vlastní význam (`data-u` = druh, `data-klic`): To hlavní, doporučení, nález, popis,
  naměřené číslo; dál `data-kotva` (čeho se text týká), `data-cislo` + `data-beh` (řádek
  s výsledkem), `data-prvek` (graf) a komentáře `<!--cast id blok-->` kolem částí. Hotová zpráva
  žádnou z těch značek nemá (`MARKS`). Nová šablona bloku nic navíc nepotřebuje; že se v ní dá kliknout
  na každý text, hlídají testy (`neklikaci_texty`).
- **Vyřazení**: křížky přidá `markup._Pass._piece` / `_remove` sám – řádkům tabulek, kartám
  a grafům; šablona značí jen test (`data-test`), jedno měření (`data-varianta` =
  `removed.variant`), ukazatel v záhlaví týmové tabulky (`data-ukazatel`) a co jde vyřadit
  z hlavičky (`data-prvek`). Akce `vyradit` (`druh` = `cast`, `ukazatel`, `test`, `klient`,
  `prvek`, `veta`…) a `vyradit-jen`. Co z výsledků zmizí, rozhoduje `apps/reports/removed.py`
  (`Removed.covers`), ptají se ho tabulky, karty, grafy, postava i fakta. Že je část vyřazená,
  a ne chybějící, řekne `blocks.is_decided`. Text složený aplikací obnoví
  `services.follow_results` a `team.follow_results`.
- **Obecné věty**: podklady zprávy nesou i nezkrácené seznamy (`context["everything"]`, u týmu
  `data["vse"]`). Nová věta „nic nevyšlo“ (třída `prazdne`) patří do `blocks.EMPTY_SENTENCES`
  a v šabloně pod podmínku `b.vyprazdnena`; hlavní zprávy porovnává `block_data.highlights`, text
  `narrative.holds_for_all` (jazykovému modelu to řekne fakt `jak_psat_o_vysledcich`).
- **Co úprava udělá**: `apps/reports/edits.py` (přepsat, vyřadit, vrátit, části, krok zpět),
  uložené znění `apps/reports/adjust.py` (`Report.adjustments`, klíč s koncovkou `@trener` =
  jen pro jednoho čtenáře, `for_reader`), oprava čísla `apps/reports/corrections.py`. Kroky zpět
  jsou v `Report.edit_steps` (nejvýš 40, psaní do jednoho pole do 90 s je jeden krok), vydáním
  se smažou. Migrace `0026_upravy_primo_ve_zprave`. V týmové zprávě se do úprav ukládají kódy
  klientů, jména se doplní podle čtenáře.
- Registr bloků `apps/reports/blocks.py` – `BlockType` (klíč, název, skupina,
  šablona, volby `Option`, povinnost `vzdy` / `s_duvodem`, pevná pozice),
  `normalize` (platná skladba), `instances` (bloky k vykreslení s čísly
  kapitol), `from_post`, `options_from_post`, `add`, `remove`,
  `hidden_with_reason`, `mentions_hidden`; šablony `composition_for`,
  `normalize_template`, `presets` / `preset`.
- Model `Report.composition` (skladba), `Report.composition_source`
  (podle čeho vznikla), `ReportTemplate` (organizace, druh zprávy, čtenář,
  produkt, sport nebo obecná, skladba, kdo upravil). Migrace
  `0015_skladba_zpravy`, `0016_sablony_zprav`, `0022_sablona_produktu`
  (`ReportTemplate.product`; v adrese šablony klíč `p-<kód produktu>`).
- Produkty dne ve zprávě: `apps/measurements/selection.py` (`session_products`,
  `report_products`), blok `produkty` (`block_data.products`, šablona
  `reports/bloky/produkty.html`), kapitoly výsledků `services._product_chapters`
  (klíč `kapitola` u výsledků testu), ve snímku vydané zprávy `produkty`, ve
  faktech pro model `produkty` a pokyn `prompts.PRODUCT_RULE`.
- Šablony bloků `templates/reports/bloky/*.html`; `templates/reports/report.html`
  je jen obal, který bloky vykreslí v pořadí skladby. Filtry `klicove`
  a `prvnich` v `apps/reports/templatetags/bloky.py`.
- Pohledy: `apps/reports/template_views.py` (Jak zpráva vypadá: přehled, úprava, náhled);
  dřívější adresy `/skladba/` a `/upravit-cast/` vedou na stránku zprávy. Náhledy smí do rámu
  jen na stejné adrese.
- Data nových bloků `apps/reports/block_data.py` (z kontextu zprávy), grafy
  `apps/reports/svg.py` (`radar_svg`, `percentile_bars_svg`, `band_rows_svg`,
  `compare_bars_svg`, `scatter_svg`), fakta pro model `blocks.filter_facts`.
- Živá verze `apps/reports/web.py` (`render`, `instances`, `result_cards`,
  `trend_charts`), šablony `templates/reports/web.html`
  a `templates/reports/bloky_web/*.html` (blok bez vlastní webové podoby
  použije `_obecny.html`), pole `Report.rendered_web` (migrace
  `0017_ziva_verze`), v portálu `_live_or_print` (`?tisk=1` = tisková podoba),
  v aplikaci `report_preview?zive=1` (šablona `reports/web_frame.html`). Proužek „šum, nebo skutečná změna“
  kreslí `svg.noise_svg`.
- Návrh skladby od modelu `apps/reports/proposal.py` (`start` / `run` na
  pozadí, `propose`, `validate`, `caption_problems`, `accept`, `discard`,
  `for_page`; pevné pokyny `RULES`), stav v `Report.composition_proposal`
  (běží / hotovo / chyba / přijato / zahozeno), na průběh se stránka ptá akcí `stav`. Věty pod grafy jsou volby bloků
  (`blocks.CAPTIONS`, šablona `reports/bloky/_popisek.html`). Otisk skladby
  pro souhrn `blocks.facts_signature`, pole `Report.summary_skladba`,
  `services.summary_outdated`. Migrace `0018_navrh_skladby`.
- Souhrn za období: druh `blocks.PERIOD` (`report_kind`), bloky `obdobi_*`
  (šablony `templates/reports/bloky/obdobi_*.html`), výchozí skladba
  `SHORT` a `DEFAULTS[PERIOD]`, hotové podoby `_presets_period`; `period.build_draft` skladbu
  bere ze šablony (nová verze ji převezme), `period.facts` fakta filtruje podle
  skladby (`filter_facts(..., kind=PERIOD)`), `period.context` přidá bloky.
  Obal `reports/report.html` je společný; hlavní zprávy za období
  `block_data._period_highlights`, živá verze `web.period_trend_charts`.
- Týmová zpráva: model `TeamReport` (migrace `0019_tymova_zprava`; trenér,
  balíček, období, klienti M2M, skladba, souhrn, `snapshot`), výpočet
  a životní cyklus `apps/reports/team.py` (`compute`, `build_draft`, `release`,
  `withdraw`, `delete_draft`, `names`, `coach_may_open`), pohledy
  `apps/reports/team_views.py` (laboratoř) a `portal.views.coach_team_report`,
  druh `blocks.TEAM` s bloky `tym_*`, graf `svg.team_strip_svg`, týmová
  tabulka `analytics.team.team_table(..., until=)`. Stránka a úpravy jsou společné se
  zprávou klienta (`_nahled_zpravy.html`, `edit_api.py`).
- Uložené texty: model `SavedText` (migrace `0027_ulozene_texty`; druh `text`, `rada`,
  `genetika`), pravidla `apps/reports/saved_texts.py` (`offer`, `save`, `change`, `may_edit`),
  přehled `saved_text_views.py`, akce `ulozit-text` a `pridat` s `ulozit=1` v `edit_api.py`,
  šablony `_ulozene.html` a `_ulozene_volby.html` (text nese volba výběru sama).
- V textech týmové zprávy (`summary`, `custom_note`, úpravy, vlastní části) jsou jen kódy
  `[[FTVS-0001]]`: při uložení `markup.names_to_codes`, na stránce `codes_to_names`, ve zprávě
  `codes_in_html` podle toho, kdo ji čte.
- Co to znamená pro váš sport: `apps/reports/sport_profile.py` (profil vůči
  nárokům sportu, závěr, fakta pro model), blok `naroky`; dřív celý ručně psaný závěr je
  v `Report.conclusion` a jde vrátit k výsledkům; zdroje jen
  lékaři `prompts.cites_sources`, `narrative.without_citations`. Viz
  [naroky-sportu.md](naroky-sportu.md).
- Úpravy zprávy: `apps/reports/adjust.py` – `Report.adjustments`
  (`{druh: {klíč: záznam}}`, druhy `nalez`, `doporuceni`, `text`, `popis`,
  `ukazatel`, `test`, `klient`…; akce `skryt` / `prepsat`), klíč nálezu `finding_key` (pravidlo
  + ukazatel a upřesnění, přežije přepočet), `apply_findings`,
  `recommendation_items`, `metric_texts` / `apply_text`, `hidden_metrics`,
  `filter_facts`, `findings_and_citations`, `save` / `revert`, `resolve`,
  `overview` (s tím, zda se úprava uplatnila), `machine_readable`,
  `carry_over` (nová verze), `allowed_numbers` (kontrola čísel nového znění),
  `correction_url`. Stránka `adjust_views.report_adjust` (šablona
  `reports/adjust.html`), režim úprav náhledu `report_preview?upravy=1`
  (odkazy `reports/bloky/_uprava.html`, jen u konceptu a s oprávněním).
  `facts.build(..., adjustments=)`, `narrative.compose_report(...,
  adjustments=)`, `results.protocol_results(..., hidden=)`,
  `body_svg.figure(..., exclude=)`. Snímek při vydání nese `upravy`.
- Přepočet po opravě dat `services.data_changed(session)` (zadávání hodnot,
  import); stav souhrnu `services.summary_state` (`skladba` / `data`), otisk
  faktů `Report.summary_facts` (`adjust.facts_fingerprint`). Oprava ze zprávy:
  `measurements.views._correction_report` (`?oprava=<zpráva>`),
  `_save_grid` vrací `GridSave` (nové hodnoty, opravy původně → nově,
  `ReasonMissing` bez důvodu). Migrace `0020_upravy_zpravy`.
- Souvislosti mezi metodikami: `apps/reports/souvislosti.py` – `visible`
  (souvislost s genetikou jen čtenáři s vydanou genetickou zprávou a souhlasem;
  `genetics.report.released_for`), `split` (nálezy × souvislosti), `items`
  (položky kapitoly a snímku), `facts` (pro model bez genotypu), `forbidden` /
  `text_problems` (nepřípustné výroky – `genetics.report.forbidden_hits`).
  Blok `souvislosti` (šablona `reports/bloky/souvislosti.html`), kontext
  `connections` a `measurement_note`, snímek `connections`, příloha
  `souvislosti`; otisk skladby se mění jen skrytím bloku (`bez_souvislosti`).
- Testy: `tests/test_zpravy_k_vydani.py` (tři místa), `tests/test_zpravy_ctenari.py`
  (jedno vydání, nabídka doporučení, staré koncepty), pomůcky `tests/zpravy.py`
  (`formular`, `podrobna`), `tests/test_zpravy_skladba.py`, `tests/test_zpravy_sablony.py`,
  `tests/test_zpravy_nove_bloky.py`, `tests/test_zpravy_ziva_verze.py`,
  `tests/test_zpravy_navrh_ai.py`, `tests/test_zpravy_obdobi_bloky.py`,
  `tests/test_zpravy_tymove.py`, `tests/test_zpravy_upravy.py`,
  `tests/test_zpravy_klikani.py`, `tests/test_zpravy_vyrazeni.py`, `tests/test_souvislosti.py`.
