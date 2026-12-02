SELECT
    'hier-' || hh.id as id,
    hh.typ,
    h1.ident_cely as heslo_nadrazene,
    h2.ident_cely as heslo_podrazene
FROM heslar_hierarchie hh
LEFT JOIN heslar h1 ON hh.heslo_nadrazene = h1.id
LEFT JOIN heslar h2 ON hh.heslo_podrazene = h2.id;
