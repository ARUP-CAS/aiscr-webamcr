SELECT
    t.obdobi,
    l1.heslo AS obdobi_pom,
    t.rok_od_min,
    t.rok_od_max,
    t.rok_do_min,
    t.rok_do_max,
    t.poznamka
FROM heslar_datace t
LEFT JOIN heslar l1 ON l1.ident_cely = t.obdobi;
