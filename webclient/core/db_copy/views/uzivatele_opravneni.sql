SELECT
    t.uzivatel,
    l1.email AS uzivatel_pom,
    t.skupina
FROM uzivatele_opravneni t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.uzivatel;
