SELECT
    'ruian-' || ro.kod as kod,
    ro.nazev,
    ro.nazev_en,
    ro.spz,
    'ruian-' || rk.kod as kraj,
    ST_asText(ro.definicni_bod) as definicni_bod,
    ST_asText(ro.hranice) as hranice
FROM ruian_okres ro
LEFT JOIN ruian_kraj rk ON rk.id = ro.kraj;
