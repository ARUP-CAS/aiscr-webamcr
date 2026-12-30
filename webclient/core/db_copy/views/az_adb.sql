SELECT
    t.ident_cely,
    t.dokumentacni_jednotka,
    t.uzivatelske_oznaceni_sondy,
    t.trat,
    t.cislo_popisne,
    t.parcelni_cislo,
    t.typ_sondy,
    l1.heslo AS typ_sondy_pom,
    t.podnet,
    l2.heslo AS podnet_pom,
    t.stratigraficke_jednotky,
    t.autor_popisu,
    l3.vypis_cely AS autor_popisu_pom,
    t.rok_popisu,
    t.autor_revize,
    l4.vypis_cely AS autor_revize_pom,
    t.rok_revize,
    t.sm5,
    t.poznamka
FROM az_adb t
LEFT JOIN heslar l1 ON l1.ident_cely = t.typ_sondy
LEFT JOIN heslar l2 ON l2.ident_cely = t.podnet
LEFT JOIN osoby l3 ON l3.ident_cely = t.autor_popisu
LEFT JOIN osoby l4 ON l4.ident_cely = t.autor_revize;
