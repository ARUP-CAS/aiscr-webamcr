SELECT
    t.dokument,
    t.jazyk,
    l1.heslo AS jazyk_pom
FROM dokumenty_jazyky t
LEFT JOIN heslar l1 ON l1.ident_cely = t.jazyk;
