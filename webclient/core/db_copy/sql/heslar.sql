SELECT
    h.ident_cely,
    (SELECT nazev FROM heslar_nazev hn WHERE hn.id = h.nazev_heslare) AS nazev_heslare,
    h.heslo,
    h.heslo_en,
    h.popis,
    h.popis_en,
    h.zkratka,
    h.razeni
FROM heslar h;
