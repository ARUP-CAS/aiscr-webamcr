SELECT
    t.id,
    t.heslo,
    l1.heslo AS heslo_pom,
    t.zdroj,
    t.nazev_kodu,
    t.kod,
    t.uri,
    t.scheme_uri,
    t.skos_mapping_relation
FROM heslar_odkazy t
LEFT JOIN heslar l1 ON l1.ident_cely = t.heslo;
