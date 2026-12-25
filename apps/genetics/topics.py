"""
Jak se geny jmenují pro klienta. Dřívější podtitul → téma; používá ho migrace 0011 a načtení
staršího balíčku (transfer.py), aby se do katalogu nevrátily odborné názvy.
"""

TOPICS = {
    "rs762551": ("Kofein a individuální odezva", "Kofein"),
    "rs1799752": ("Vytrvalost a výkonový kontext", "Vytrvalost"),
    "rs8192678": ("Vytrvalost a adaptační kontext", "Reakce na trénink"),
    "rs12722": ("Pojivové tkáně a zatížení", "Šlachy a vazy"),
    "rs1800795": ("Regenerace v kontextu zátěže", "Regenerace"),
    "rs4988235": ("Trávení laktózy", "Mléko a laktóza"),
    "rs9939609": ("Hmotnost a stravovací kontext", "Chuť k jídlu a hmotnost"),
    "rs7903146": ("Metabolický kontext výživy", "Metabolismus cukrů"),
    "rs1049434": ("Intenzivní zátěž a laktátový metabolismus", "Přenos laktátu"),
}
# Písmena na kartě jsou jako v článcích podle genu, který leží na záporném vlákně DNA – databáze
# dbSNP a laboratoř píšící kladné vlákno je uvádějí opačně (GeneVariant.opposite_strand).
OPPOSITE_STRAND = ("rs1049434",)
# Dřívější a nová poznámka k zápisu (mění se jen tam, kde ji nikdo neupravil).
STRAND_NOTES = {
    "rs1800795": ("", "Písmena na kartě odpovídají kladnému vláknu DNA (databáze dbSNP) i zápisu "
                      "-174G>C v článcích. Ověřte na vzorovém výsledku laboratoře."),
    "rs9939609": ("", "Písmena na kartě odpovídají kladnému vláknu DNA (databáze dbSNP); alela A "
                      "je ta, kterou články spojují s vyšším BMI. Ověřte na vzorovém výsledku "
                      "laboratoře."),
    "rs1049434": ("A/T varianta je strandově nejednoznačná: genotyp nelze orientovat jen z písmen "
                  "alel. Před převodem zápisu laboratoře potvrdit metodu a vlákno.",
                  "Písmena na kartě jsou jako v článcích (A1470T), tedy podle genu. Gen leží na "
                  "záporném vlákně DNA, proto je databáze dbSNP a laboratoř píšící kladné vlákno "
                  "uvádějí opačně (A a T prohozené). Aplikace s tím při potvrzení zápisu počítá; "
                  "ověřte to na vzorovém výsledku laboratoře."),
}
# Geny bez původních podkladů: vypnuté, dokud je garant nezapne.
WITHOUT_BACKGROUND = ("rs9939609", "rs7903146", "rs1049434")


def renamed(rsid: str, subtitle: str) -> str:
    """Téma místo dřívějšího podtitulu; vlastní název zůstane."""
    old, new = TOPICS.get(rsid, ("", ""))
    return new if old and subtitle == old else subtitle
