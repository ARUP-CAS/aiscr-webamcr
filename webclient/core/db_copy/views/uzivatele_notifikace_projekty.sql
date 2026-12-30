SELECT
    t.uzivatel,
    l1.email AS uzivatel_pom,
    t.ruian,
    COALESCE(l2.nazev, l3.nazev, l4.nazev) AS ruian_pom
FROM uzivatele_notifikace_projekty t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.uzivatel
LEFT JOIN ruian_katastr l2 ON l2.kod = t.ruian
LEFT JOIN ruian_okres l3 ON l3.kod = t.ruian
LEFT JOIN ruian_kraj l4 ON l4.kod = t.ruian;
