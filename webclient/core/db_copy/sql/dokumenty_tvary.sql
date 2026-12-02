SELECT
    'tvar-' || t.id as id,
    d.ident_cely as dokument,
    (SELECT ident_cely FROM heslar h WHERE h.id = t.tvar) as tvar,
    t.poznamka
FROM tvar t
LEFT JOIN dokument d ON t.dokument = d.id;
