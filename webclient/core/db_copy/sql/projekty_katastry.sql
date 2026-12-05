SELECT
    pr.ident_cely as projekt,
    'ruian-' || rk.kod as katastr
FROM projekt_katastr pk
LEFT JOIN projekt pr ON pk.projekt_id = pr.id
LEFT JOIN ruian_katastr rk ON pk.katastr_id = rk.id;
