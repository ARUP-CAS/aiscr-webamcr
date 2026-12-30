SELECT
    t.ident_cely,
    t.nazev,
    t.nazev_en,
    t.nazev_zkraceny,
    t.nazev_zkraceny_en,
    t.soucast,
    l1.nazev_zkraceny AS soucast_pom,
    t.typ_organizace,
    l2.heslo AS typ_organizace_pom,
    t.oao,
    t.mesicu_do_zverejneni,
    t.zverejneni_pristupnost,
    l3.heslo AS zverejneni_pristupnost_pom,
    t.email,
    t.telefon,
    t.adresa,
    t.ico,
    t.zanikla,
    t.cteni_dokumentu,
    t.ror,
    t.licence,
    l4.heslo AS licence_pom,
    t.web
FROM organizace t
LEFT JOIN organizace l1 ON l1.ident_cely = t.soucast
LEFT JOIN heslar l2 ON l2.ident_cely = t.typ_organizace
LEFT JOIN heslar l3 ON l3.ident_cely = t.zverejneni_pristupnost
LEFT JOIN heslar l4 ON l4.ident_cely = t.licence;
