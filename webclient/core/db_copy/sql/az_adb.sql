SELECT
    adb.ident_cely,
    (SELECT ident_cely FROM dokumentacni_jednotka dj WHERE dj.id = adb.dokumentacni_jednotka) as dokumentacni_jednotka,
    adb.uzivatelske_oznaceni_sondy,
    adb.trat,
    adb.cislo_popisne,
    adb.parcelni_cislo,
    (SELECT ident_cely FROM heslar h WHERE h.id = adb.typ_sondy) as typ_sondy,
    (SELECT ident_cely FROM heslar h WHERE h.id = adb.podnet) as podnet,
    adb.stratigraficke_jednotky,
    (SELECT ident_cely FROM osoba os WHERE os.id = adb.autor_popisu) as autor_popisu,
    adb.rok_popisu,
    (SELECT ident_cely FROM osoba os WHERE os.id = adb.autor_revize) as autor_revize,
    adb.rok_revize,
    (SELECT mapno FROM kladysm5 sm WHERE sm.gid = adb.sm5) as sm5,
    adb.poznamka
FROM adb;
