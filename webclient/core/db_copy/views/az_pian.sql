SELECT
    t.ident_cely,
    t.stav,
    t.typ,
    l1.heslo AS typ_pom,
    t.presnost,
    l2.heslo AS presnost_pom,
    t.zm10,
    t.zm50,
    t.geom_system,
    t.geom,
    t.geom_sjtsk
FROM az_pian t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ
LEFT JOIN heslar l2 ON l2.ident_cely = t.presnost;
