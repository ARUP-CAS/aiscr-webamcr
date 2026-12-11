SELECT
    t.uzivatel,
    l1.email AS uzivatel_pom,
    t.notifikace
FROM uzivatele_notifikace t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.uzivatel;
