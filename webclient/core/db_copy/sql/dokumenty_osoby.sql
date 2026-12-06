SELECT
    d.ident_cely as dokument,
    (SELECT ident_cely FROM osoba os WHERE os.id = dos.osoba) as osoba
FROM dokument_osoba dos
LEFT JOIN dokument d ON dos.dokument = d.id;
