SELECT
    t.ident_cely,
    t.vazba,
    t.obdobi,
    l1.heslo AS obdobi_pom,
    t.jistota,
    t.presna_datace,
    t.areal,
    l2.heslo AS areal_pom,
    t.poznamka
FROM komponenty t
LEFT JOIN heslar l1 ON l1.ident_cely = t.obdobi
LEFT JOIN heslar l2 ON l2.ident_cely = t.areal;
