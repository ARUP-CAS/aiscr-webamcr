SELECT
    t.ident_cely,
    t.igsn,
    t.projekt,
    t.stav,
    t.pristupnost,
    l1.heslo AS pristupnost_pom,
    t.evidencni_cislo,
    t.katastr,
    l2.nazev AS katastr_pom,
    t.lokalizace,
    t.geom_system,
    t.geom,
    t.geom_sjtsk,
    t.hloubka,
    t.okolnosti,
    l3.heslo AS okolnosti_pom,
    t.nalezce,
    l4.vypis_cely AS nalezce_pom,
    t.datum_nalezu,
    t.predano_organizace,
    l5.nazev_zkraceny AS predano_organizace_pom,
    t.predano,
    t.obdobi,
    l6.heslo AS obdobi_pom,
    t.presna_datace,
    t.druh_nalezu,
    l7.heslo AS druh_nalezu_pom,
    t.specifikace,
    l8.heslo AS specifikace_pom,
    t.pocet,
    t.poznamka
FROM samostatne_nalezy t
LEFT JOIN heslar l1 ON l1.ident_cely = t.pristupnost
LEFT JOIN ruian_katastr l2 ON l2.kod = t.katastr
LEFT JOIN heslar l3 ON l3.ident_cely = t.okolnosti
LEFT JOIN osoby l4 ON l4.ident_cely = t.nalezce
LEFT JOIN organizace l5 ON l5.ident_cely = t.predano_organizace
LEFT JOIN heslar l6 ON l6.ident_cely = t.obdobi
LEFT JOIN heslar l7 ON l7.ident_cely = t.druh_nalezu
LEFT JOIN heslar l8 ON l8.ident_cely = t.specifikace;
