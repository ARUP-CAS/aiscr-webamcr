SELECT
    t.kod,
    t.nazev,
    t.okres,
    l1.nazev AS okres_pom,
    t.pian,
    t.definicni_bod,
    t.hranice
FROM ruian_katastr t
LEFT JOIN ruian_okres l1 ON l1.kod = t.okres;
