SELECT
    dc.ident_cely as dokument_cast,
    (SELECT 'ruian-' || kod FROM ruian_katastr kat WHERE kat.id = na.katastr) as katastr,
    na.rok_zahajeni,
    na.rok_ukonceni,
    na.lokalizace,
    na.popis,
    na.poznamka,
    na.pian
FROM neident_akce na
LEFT JOIN dokument_cast dc ON na.dokument_cast = dc.id;
