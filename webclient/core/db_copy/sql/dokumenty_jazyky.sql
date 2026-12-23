SELECT
    d.ident_cely as dokument,
    (SELECT ident_cely FROM heslar h WHERE h.id = dj.jazyk) as jazyk
FROM dokument_jazyk dj
LEFT JOIN dokument d ON dj.dokument = d.id;
