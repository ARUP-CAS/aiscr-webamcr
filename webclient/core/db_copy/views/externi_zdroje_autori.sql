SELECT
    t.externi_zdroj,
    t.autor,
    l1.vypis_cely AS autor_pom,
    t.poradi
FROM externi_zdroje_autori t
LEFT JOIN osoby l1 ON l1.ident_cely = t.autor;
