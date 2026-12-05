SELECT
    let.ident_cely,
    let.uzivatelske_oznaceni,
    let.datum,
    let.hodina_zacatek,
    let.hodina_konec,
    (SELECT ident_cely FROM heslar h WHERE h.id = let.letiste_start) as letiste_start,
    (SELECT ident_cely FROM heslar h WHERE h.id = let.letiste_cil) as letiste_cil,
    (SELECT ident_cely FROM osoba os WHERE os.id = let.pozorovatel) as pozorovatel,
    (SELECT ident_cely FROM organizace org WHERE org.id = let.organizace) as organizace,
    let.fotoaparat,
    let.pilot,
    let.typ_letounu,
    let.ucel_letu,
    (SELECT ident_cely FROM heslar h WHERE h.id = let.pocasi) as pocasi,
    (SELECT ident_cely FROM heslar h WHERE h.id = let.dohlednost) as dohlednost
FROM let;
