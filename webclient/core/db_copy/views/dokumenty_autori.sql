SELECT
    t.dokument,
    t.autor,
    l1.vypis_cely AS autor_pom,
    t.poradi
FROM dokumenty_autori t
LEFT JOIN osoby l1 ON l1.ident_cely = t.autor;
