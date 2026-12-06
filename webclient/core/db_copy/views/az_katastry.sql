SELECT
    t.archeologicky_zaznam,
    t.katastr,
    l1.nazev AS katastr_pom
FROM az_katastry t
LEFT JOIN ruian_katastr l1 ON l1.kod = t.katastr;
