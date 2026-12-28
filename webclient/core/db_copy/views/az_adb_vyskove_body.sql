SELECT
    t.ident_cely,
    t.adb,
    t.typ,
    l1.heslo AS typ_pom,
    t.geom
FROM az_adb_vyskove_body t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ;
