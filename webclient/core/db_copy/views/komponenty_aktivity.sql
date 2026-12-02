SELECT
    t.komponenta,
    t.aktivita,
    l1.heslo AS aktivita_pom
FROM komponenty_aktivity t
LEFT JOIN heslar l1 ON l1.ident_cely = t.aktivita;
