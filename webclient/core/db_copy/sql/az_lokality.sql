SELECT
    az.ident_cely,
    l.igsn,
    az.stav,
    (SELECT ident_cely FROM heslar h WHERE h.id = az.pristupnost) as pristupnost,
    (SELECT 'ruian-' || kod FROM ruian_katastr kat WHERE kat.id = az.hlavni_katastr) as hlavni_katastr,
    l.nazev,
    az.uzivatelske_oznaceni,
    (SELECT ident_cely FROM heslar h WHERE h.id = l.typ_lokality) as typ_lokality,
    (SELECT ident_cely FROM heslar h WHERE h.id = l.druh) as druh,
    (SELECT ident_cely FROM heslar h WHERE h.id = l.zachovalost) as zachovalost,
    (SELECT ident_cely FROM heslar h WHERE h.id = l.jistota) as jistota,
    l.popis,
    l.poznamka
FROM archeologicky_zaznam az
LEFT JOIN lokalita l ON l.archeologicky_zaznam = az.id
WHERE az.typ_zaznamu = 'L';
