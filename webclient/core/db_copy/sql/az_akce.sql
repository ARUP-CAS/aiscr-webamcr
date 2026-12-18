SELECT
    az.ident_cely,
    az.stav,
    a.typ,
    (SELECT ident_cely FROM projekt p WHERE p.id = a.projekt) as projekt,
    (SELECT ident_cely FROM heslar h WHERE h.id = az.pristupnost) as pristupnost,
    (SELECT 'ruian-' || kod FROM ruian_katastr kat WHERE kat.id = az.hlavni_katastr) as hlavni_katastr,
    az.uzivatelske_oznaceni,
    a.lokalizace_okolnosti,
    a.je_nz,
    a.odlozena_nz,
    (SELECT ident_cely FROM osoba os WHERE os.id = a.hlavni_vedouci) as hlavni_vedouci,
    (SELECT ident_cely FROM organizace org WHERE org.id = a.organizace) as organizace,
    (SELECT ident_cely FROM heslar h WHERE h.id = a.specifikace_data) as specifikace_data,
    a.datum_zahajeni,
    a.datum_ukonceni,
    (SELECT ident_cely FROM heslar h WHERE h.id = a.hlavni_typ) as hlavni_typ,
    (SELECT ident_cely FROM heslar h WHERE h.id = a.vedlejsi_typ) as vedlejsi_typ,
    a.ulozeni_nalezu,
    a.ulozeni_dokumentace,
    a.souhrn_upresneni
FROM archeologicky_zaznam az
LEFT JOIN akce a ON a.archeologicky_zaznam = az.id
WHERE az.typ_zaznamu = 'A';
