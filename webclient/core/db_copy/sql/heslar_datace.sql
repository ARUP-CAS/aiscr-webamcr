SELECT
    h.ident_cely as obdobi,
    hd.rok_od_min,
    hd.rok_od_max,
    hd.rok_do_min,
    hd.rok_do_max,
    hd.poznamka
FROM heslar_datace hd
LEFT JOIN heslar h ON hd.obdobi = h.id;
