SELECT
    t.id,
    t.typ,
    t.heslo_nadrazene,
    l1.heslo AS heslo_nadrazene_pom,
    t.heslo_podrazene,
    l2.heslo AS heslo_podrazene_pom
FROM heslar_hierarchie t
LEFT JOIN heslar l1 ON l1.ident_cely = t.heslo_nadrazene
LEFT JOIN heslar l2 ON l2.ident_cely = t.heslo_podrazene;
