SELECT
    'ruian-' || rk.kod as kod,
    rk.nazev,
    'ruian-' || ro.kod as okres,
    (SELECT p.ident_cely FROM pian p WHERE p.id = rk.pian_id) AS pian,
    ST_asText(rk.definicni_bod) as definicni_bod,
    ST_asText(rk.hranice) as hranice
FROM ruian_katastr rk
LEFT JOIN ruian_okres ro ON ro.id = rk.okres;
