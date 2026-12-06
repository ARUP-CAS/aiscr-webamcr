SELECT
    t.id,
    t.vazba,
    t.datum_zmeny,
    t.uzivatel,
    l1.email AS uzivatel_pom,
    t.typ_zmeny,
    t.poznamka
FROM historie t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.uzivatel;
