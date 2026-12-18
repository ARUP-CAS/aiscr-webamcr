SELECT
    t.id,
    t.stav,
    t.vedouci,
    l1.email AS vedouci_pom,
    t.spolupracovnik,
    l2.email AS spolupracovnik_pom
FROM uzivatele_spoluprace t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.vedouci
LEFT JOIN uzivatele l2 ON l2.ident_cely = t.spolupracovnik;
