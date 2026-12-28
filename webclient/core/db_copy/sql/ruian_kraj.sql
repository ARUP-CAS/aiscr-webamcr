SELECT
    'ruian-' || rk.kod as kod,
    rk.nazev,
    rk.nazev_en,
    rk.rada_id,
    ST_asText(rk.definicni_bod) as definicni_bod,
    ST_asText(rk.hranice) as hranice,
    rk.email
FROM ruian_kraj rk;
