SELECT
    dc.ident_cely,
    d.ident_cely as dokument,
    (SELECT ident_cely FROM archeologicky_zaznam az WHERE az.id = dc.archeologicky_zaznam) as archeologicky_zaznam,
    (SELECT ident_cely FROM projekt p WHERE p.id = dc.projekt) as projekt,
    dc.poznamka
FROM dokument_cast dc
LEFT JOIN dokument d ON dc.dokument = d.id;
