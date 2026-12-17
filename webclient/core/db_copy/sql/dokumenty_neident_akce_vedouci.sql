SELECT
    dc.ident_cely as neident_akce,
    (SELECT ident_cely FROM osoba os WHERE os.id = nav.vedouci) as vedouci
FROM neident_akce_vedouci nav
LEFT JOIN dokument_cast dc ON nav.neident_akce = dc.id;
