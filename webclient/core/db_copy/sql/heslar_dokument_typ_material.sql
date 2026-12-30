SELECT
    'hdtm-' || hdtm.id as id,
    h1.ident_cely as dokument_typ,
    h2.ident_cely as dokument_material
FROM heslar_dokument_typ_material hdtm
LEFT JOIN heslar h1 ON hdtm.dokument_typ = h1.id
LEFT JOIN heslar h2 ON hdtm.dokument_material = h2.id;
