SELECT
    t.id,
    t.dokument,
    t.tvar,
    l1.heslo AS tvar_pom,
    t.poznamka
FROM dokumenty_tvary t
LEFT JOIN heslar l1 ON l1.ident_cely = t.tvar;
