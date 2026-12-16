SELECT
    az.ident_cely as archeologicky_zaznam,
    'ruian-' || rk.kod as katastr
FROM archeologicky_zaznam_katastr azk
LEFT JOIN archeologicky_zaznam az ON azk.archeologicky_zaznam_id = az.id
LEFT JOIN ruian_katastr rk ON azk.katastr_id = rk.id;
