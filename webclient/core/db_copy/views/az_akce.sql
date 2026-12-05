SELECT
    t.ident_cely,
    t.stav,
    t.typ,
    t.projekt,
    t.pristupnost,
    l1.heslo AS pristupnost_pom,
    t.hlavni_katastr,
    l2.nazev AS hlavni_katastr_pom,
    t.uzivatelske_oznaceni,
    t.lokalizace_okolnosti,
    t.je_nz,
    t.odlozena_nz,
    t.hlavni_vedouci,
    l3.vypis_cely AS hlavni_vedouci_pom,
    t.organizace,
    l4.nazev_zkraceny AS organizace_pom,
    t.specifikace_data,
    l5.heslo AS specifikace_data_pom,
    t.datum_zahajeni,
    t.datum_ukonceni,
    t.hlavni_typ,
    l6.heslo AS hlavni_typ_pom,
    t.vedlejsi_typ,
    l7.heslo AS vedlejsi_typ_pom,
    t.ulozeni_nalezu,
    t.ulozeni_dokumentace,
    t.souhrn_upresneni
FROM az_akce t
LEFT JOIN heslar l1 ON l1.ident_cely = t.pristupnost
LEFT JOIN ruian_katastr l2 ON l2.kod = t.hlavni_katastr
LEFT JOIN osoby l3 ON l3.ident_cely = t.hlavni_vedouci
LEFT JOIN organizace l4 ON l4.ident_cely = t.organizace
LEFT JOIN heslar l5 ON l5.ident_cely = t.specifikace_data
LEFT JOIN heslar l6 ON l6.ident_cely = t.hlavni_typ
LEFT JOIN heslar l7 ON l7.ident_cely = t.vedlejsi_typ;
