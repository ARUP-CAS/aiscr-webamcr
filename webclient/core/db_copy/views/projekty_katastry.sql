SELECT
    t.projekt,
    t.katastr,
    l1.nazev AS katastr_pom
FROM projekty_katastry t
LEFT JOIN ruian_katastr l1 ON l1.kod = t.katastr;
