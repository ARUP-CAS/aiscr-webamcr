SELECT
    t.id,
    t.dokument_typ,
    l1.heslo AS dokument_typ_pom,
    t.dokument_material,
    l2.heslo AS dokument_material_pom
FROM heslar_dokument_typ_material t
LEFT JOIN heslar l1 ON l1.ident_cely = t.dokument_typ
LEFT JOIN heslar l2 ON l2.ident_cely = t.dokument_material;
