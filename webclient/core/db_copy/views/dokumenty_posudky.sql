SELECT
    t.dokument,
    t.posudek,
    l1.heslo AS posudek_pom
FROM dokumenty_posudky t
LEFT JOIN heslar l1 ON l1.ident_cely = t.posudek;
