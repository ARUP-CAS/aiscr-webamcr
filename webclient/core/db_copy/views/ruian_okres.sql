SELECT
    t.kod,
    t.nazev,
    t.nazev_en,
    t.spz,
    t.kraj,
    l1.nazev AS kraj_pom,
    t.definicni_bod,
    t.hranice
FROM ruian_okres t
LEFT JOIN ruian_kraj l1 ON l1.kod = t.kraj;
