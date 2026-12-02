// Globální výchozí nastavení bootstrap-select (musí se načíst po bootstrap-select.js).
//
// Virtuální scrollování se vypíná, protože bootstrap-select 1.14.0-beta3 počítá pozice položek z jedné pevné
// výšky řádku. Pokud se dlouhé názvy zalamují (viz white-space: normal v _app-global.scss), výšky řádků se liší
// a u selectů s 600 a více položkami (např. organizace) se scrollbar na konci seznamu neustále vrací zpět.
// Navíc si virtuální režim dopočítává šířku menu sám a může ji roztáhnout přes celé okno (issue #4573).
// Pro stovky položek (nejvýše jednotky tisíc) je vykreslení celého seznamu bez problémů; velké číselníky
// (osoby, katastry) používají autocomplete.
if (window.jQuery && jQuery.fn.selectpicker && jQuery.fn.selectpicker.Constructor) {
    jQuery.fn.selectpicker.Constructor.DEFAULTS.virtualScroll = false;
}
