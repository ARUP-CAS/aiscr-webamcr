SELECT
    t.ident_cely,
    t.doi,
    t.stav,
    t.typ,
    l1.heslo AS typ_pom,
    t.rok_vydani_vzniku,
    t.nazev,
    t.sbornik_nazev,
    t.edice_rada,
    t.casopis_denik_nazev,
    t.casopis_rocnik,
    t.isbn,
    t.issn,
    t.misto,
    t.vydavatel,
    t.datum_rd,
    t.paginace_titulu,
    t.link,
    t.typ_dokumentu,
    l2.heslo AS typ_dokumentu_pom,
    t.organizace,
    t.poznamka
FROM externi_zdroje t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ
LEFT JOIN heslar l2 ON l2.ident_cely = t.typ_dokumentu;
