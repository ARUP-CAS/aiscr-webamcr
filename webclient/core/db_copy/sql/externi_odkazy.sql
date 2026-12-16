SELECT
    'exto-' || eo.id as id,
    (SELECT ident_cely FROM archeologicky_zaznam az WHERE az.id = eo.archeologicky_zaznam) as archeologicky_zaznam,
    (SELECT ident_cely FROM externi_zdroj ez WHERE ez.id = eo.externi_zdroj) as externi_zdroj,
    eo.paginace
FROM externi_odkaz eo;
