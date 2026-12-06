SELECT
    t.ident_cely,
    t.archeologicky_zaznam,
    t.pian,
    t.typ,
    l1.heslo AS typ_pom,
    t.negativni_jednotka,
    t.nazev
FROM az_dokumentacni_jednotky t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ;
