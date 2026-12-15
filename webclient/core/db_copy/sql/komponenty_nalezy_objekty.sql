SELECT
    'nalo-' || nlo.id as id,
    k.ident_cely as komponenta,
    (SELECT ident_cely FROM heslar h WHERE h.id = nlo.druh) as druh,
    (SELECT ident_cely FROM heslar h WHERE h.id = nlo.specifikace) as specifikace,
    nlo.pocet,
    nlo.poznamka
FROM nalez_objekt nlo
LEFT JOIN komponenta k ON nlo.komponenta = k.id;
