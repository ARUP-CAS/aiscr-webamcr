SELECT
    o.ident_cely,
    o.nazev,
    o.nazev_en,
    o.nazev_zkraceny,
    o.nazev_zkraceny_en,
    (
        SELECT
            ident_cely
        FROM
            organizace s
        WHERE
            s.id = o.soucast
    ) AS soucast,
    (
        SELECT
            ident_cely
        FROM
            heslar h
        WHERE
            h.id = o.typ_organizace
    ) AS typ_organizace,
    o.oao,
    o.mesicu_do_zverejneni,
    (
        SELECT
            ident_cely
        FROM
            heslar h
        WHERE
            h.id = o.zverejneni_pristupnost
    ) AS zverejneni_pristupnost,
    o.email,
    o.telefon,
    o.adresa,
    o.ico,
    o.zanikla,
    o.cteni_dokumentu,
    o.ror,
    (
        SELECT
            ident_cely
        FROM
            heslar h
        WHERE
            h.id = o.licence_id
    ) AS licence,
    web
FROM
    organizace o;
