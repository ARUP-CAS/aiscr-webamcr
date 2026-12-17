SELECT
    t.dokument_cast,
    t.katastr,
    l1.nazev AS katastr_pom,
    t.rok_zahajeni,
    t.rok_ukonceni,
    t.lokalizace,
    t.popis,
    t.poznamka,
    t.pian
FROM dokumenty_neident_akce t
LEFT JOIN ruian_katastr l1 ON l1.kod = t.katastr;
