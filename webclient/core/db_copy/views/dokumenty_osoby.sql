SELECT
    t.dokument,
    t.osoba,
    l1.vypis_cely AS osoba_pom
FROM dokumenty_osoby t
LEFT JOIN osoby l1 ON l1.ident_cely = t.osoba;
