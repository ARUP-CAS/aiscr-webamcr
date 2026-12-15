SELECT
    t.ident_cely,
    t.uzivatelske_oznaceni,
    t.datum,
    t.hodina_zacatek,
    t.hodina_konec,
    t.letiste_start,
    l1.heslo AS letiste_start_pom,
    t.letiste_cil,
    l2.heslo AS letiste_cil_pom,
    t.pozorovatel,
    l3.vypis_cely AS pozorovatel_pom,
    t.organizace,
    l4.nazev_zkraceny AS organizace_pom,
    t.fotoaparat,
    t.pilot,
    t.typ_letounu,
    t.ucel_letu,
    t.pocasi,
    l5.heslo AS pocasi_pom,
    t.dohlednost,
    l6.heslo AS dohlednost_pom
FROM dokumenty_lety t
LEFT JOIN heslar l1 ON l1.ident_cely = t.letiste_start
LEFT JOIN heslar l2 ON l2.ident_cely = t.letiste_cil
LEFT JOIN osoby l3 ON l3.ident_cely = t.pozorovatel
LEFT JOIN organizace l4 ON l4.ident_cely = t.organizace
LEFT JOIN heslar l5 ON l5.ident_cely = t.pocasi
LEFT JOIN heslar l6 ON l6.ident_cely = t.dohlednost;
