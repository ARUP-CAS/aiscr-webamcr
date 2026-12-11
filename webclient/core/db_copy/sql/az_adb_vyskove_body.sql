SELECT
    vb.ident_cely,
    (SELECT ident_cely FROM adb WHERE adb.dokumentacni_jednotka = vb.adb) as adb,
    (SELECT ident_cely FROM heslar h WHERE h.id = vb.typ) as typ,
    ST_asText(vb.geom) as geom
FROM vyskovy_bod vb;
