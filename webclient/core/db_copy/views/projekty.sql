SELECT
    t.ident_cely,
    t.stav,
    t.typ_projektu,
    l1.heslo AS typ_projektu_pom,
    t.hlavni_katastr,
    l2.nazev AS hlavni_katastr_pom,
    t.lokalizace,
    t.parcelni_cislo,
    t.geom_system,
    t.geom,
    t.geom_sjtsk,
    t.podnet,
    t.planovane_zahajeni,
    t.vedouci_projektu,
    l3.vypis_cely AS vedouci_projektu_pom,
    t.organizace,
    l4.nazev_zkraceny AS organizace_pom,
    t.uzivatelske_oznaceni,
    t.oznaceni_stavby,
    t.kulturni_pamatka,
    l5.heslo AS kulturni_pamatka_pom,
    t.kulturni_pamatka_cislo,
    t.kulturni_pamatka_popis,
    t.datum_zahajeni,
    t.datum_ukonceni,
    t.termin_odevzdani_nz
FROM projekty t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ_projektu
LEFT JOIN ruian_katastr l2 ON l2.kod = t.hlavni_katastr
LEFT JOIN osoby l3 ON l3.ident_cely = t.vedouci_projektu
LEFT JOIN organizace l4 ON l4.ident_cely = t.organizace
LEFT JOIN heslar l5 ON l5.ident_cely = t.kulturni_pamatka;
