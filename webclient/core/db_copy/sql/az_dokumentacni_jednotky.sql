SELECT
    dj.ident_cely,
    az.ident_cely as archeologicky_zaznam,
    (SELECT ident_cely FROM pian WHERE pian.id = dj.pian) as pian,
    (SELECT ident_cely FROM heslar h WHERE h.id = dj.typ) as typ,
    dj.negativni_jednotka,
    dj.nazev
FROM dokumentacni_jednotka dj
LEFT JOIN archeologicky_zaznam az ON dj.archeologicky_zaznam = az.id;
