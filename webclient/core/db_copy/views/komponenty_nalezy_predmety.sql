SELECT
    t.id,
    t.komponenta,
    t.druh,
    l1.heslo AS druh_pom,
    t.specifikace,
    l2.heslo AS specifikace_pom,
    t.pocet,
    t.poznamka
FROM komponenty_nalezy_predmety t
LEFT JOIN heslar l1 ON l1.ident_cely = t.druh
LEFT JOIN heslar l2 ON l2.ident_cely = t.specifikace;
