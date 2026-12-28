SELECT
    t.id,
    t.akce,
    t.vedouci,
    l1.vypis_cely AS vedouci_pom,
    t.organizace,
    l2.nazev_zkraceny AS organizace_pom
FROM az_akce_vedouci t
LEFT JOIN osoby l1 ON l1.ident_cely = t.vedouci
LEFT JOIN organizace l2 ON l2.ident_cely = t.organizace;
