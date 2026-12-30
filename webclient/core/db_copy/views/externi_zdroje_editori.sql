SELECT
    t.externi_zdroj,
    t.editor,
    l1.vypis_cely AS editor_pom,
    t.poradi
FROM externi_zdroje_editori t
LEFT JOIN osoby l1 ON l1.ident_cely = t.editor;
