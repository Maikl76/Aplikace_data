/*
 * Nastavení → Kolegové (templates/core/colleague.html).
 * Role předvyplní, co kolega smí, a ukáže jen otázky, které k ní patří. Ukázku vedle píše
 * server (apps/core/colleague_form.py) – tady se nic nevyhodnocuje.
 */
function kolega() {
  const d = JSON.parse(document.getElementById('kolega-data').textContent);
  const CTENAR = ['exams', 'bookings', 'genetics', 'exports'];     // co jde nastavit výzkumníkovi
  return {
    role: d.role, klienti: d.klienti, produkty: d.produkty, sporty: d.sporty, f: d.f,
    opraveno: false,                                               // po opravě červená věta zmizí
    podleRole() { this.f = Object.assign({}, d.sablony[this.role]); },
    vybira() { return ['lab', 'metodik', 'researcher'].includes(this.role); },
    smiMit(klic) { return this.role !== 'researcher' || CTENAR.includes(klic); },
    skupina(...klice) { return klice.some(k => this.smiMit(k)); },
  };
}

/* Odkaz na heslo: zkopírovat; kde to prohlížeč nedovolí, zůstane označený a stačí Ctrl+C. */
function odkazNaHeslo() {
  return {
    popis: 'Kopírovat',
    async zkopirovat() {
      const pole = this.$refs.odkaz;
      pole.focus();
      pole.select();
      let hotovo = false;
      try {
        await navigator.clipboard.writeText(pole.value);     // jen na https a na localhostu
        hotovo = true;
      } catch (chyba) {
        hotovo = document.execCommand('copy');
      }
      this.popis = hotovo ? 'Zkopírováno' : 'Stiskněte Ctrl+C';
    },
  };
}
