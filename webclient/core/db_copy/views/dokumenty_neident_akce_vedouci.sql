SELECT
    t.neident_akce,
    t.vedouci,
    l1.vypis_cely AS vedouci_pom
FROM dokumenty_neident_akce_vedouci t
LEFT JOIN osoby l1 ON l1.ident_cely = t.vedouci;
