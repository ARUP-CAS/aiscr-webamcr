SELECT
    d.ident_cely as dokument,
    (SELECT ident_cely FROM osoba os WHERE os.id = da.autor) as autor,
    da.poradi
FROM dokument_autor da
LEFT JOIN dokument d ON da.dokument = d.id;
