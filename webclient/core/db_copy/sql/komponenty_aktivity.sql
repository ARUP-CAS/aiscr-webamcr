SELECT
    k.ident_cely as komponenta,
    (SELECT ident_cely FROM heslar h WHERE h.id = ka.aktivita) as aktivita
FROM komponenta_aktivita ka
LEFT JOIN komponenta k ON ka.komponenta = k.id;
