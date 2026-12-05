SELECT
    t.ident_cely,
    t.doi,
    t.stav,
    t.let,
    t.typ_dokumentu,
    l1.heslo AS typ_dokumentu_pom,
    t.material_originalu,
    l2.heslo AS material_originalu_pom,
    t.rada,
    l3.heslo AS rada_pom,
    t.rok_vzniku,
    t.organizace,
    l4.nazev_zkraceny AS organizace_pom,
    t.pristupnost,
    l5.heslo AS pristupnost_pom,
    t.datum_zverejneni,
    t.ulozeni_originalu,
    l6.heslo AS ulozeni_originalu_pom,
    t.oznaceni_originalu,
    t.popis,
    t.poznamka,
    t.licence,
    l7.heslo AS licence_pom,
    t.cislo_objektu,
    t.format,
    l8.heslo AS format_pom,
    t.meritko,
    t.vyska,
    t.sirka,
    t.zachovalost,
    l9.heslo AS zachovalost_pom,
    t.nahrada,
    l10.heslo AS nahrada_pom,
    t.pocet_variant_originalu,
    t.odkaz,
    t.datum_vzniku,
    t.udalost_typ,
    l11.heslo AS udalost_typ_pom,
    t.udalost,
    t.zeme,
    l12.heslo AS zeme_pom,
    t.region,
    t.rok_od,
    t.rok_do,
    t.duveryhodnost,
    t.geom_system,
    t.geom,
    t.geom_sjtsk
FROM dokumenty t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ_dokumentu
LEFT JOIN heslar l2 ON l2.ident_cely = t.material_originalu
LEFT JOIN heslar l3 ON l3.ident_cely = t.rada
LEFT JOIN organizace l4 ON l4.ident_cely = t.organizace
LEFT JOIN heslar l5 ON l5.ident_cely = t.pristupnost
LEFT JOIN heslar l6 ON l6.ident_cely = t.ulozeni_originalu
LEFT JOIN heslar l7 ON l7.ident_cely = t.licence
LEFT JOIN heslar l8 ON l8.ident_cely = t.format
LEFT JOIN heslar l9 ON l9.ident_cely = t.zachovalost
LEFT JOIN heslar l10 ON l10.ident_cely = t.nahrada
LEFT JOIN heslar l11 ON l11.ident_cely = t.udalost_typ
LEFT JOIN heslar l12 ON l12.ident_cely = t.zeme;
