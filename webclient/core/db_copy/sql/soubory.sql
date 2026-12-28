WITH pom AS (
    SELECT
        sv.id,
        pr.ident_cely
    FROM soubor_vazby sv
    JOIN projekt pr ON sv.id = pr.soubory
    UNION
    SELECT
        sv.id,
        d.ident_cely
    FROM soubor_vazby sv
    JOIN dokument d ON sv.id = d.soubory
    UNION
    SELECT
        sv.id,
        sn.ident_cely
    FROM soubor_vazby sv
    JOIN samostatny_nalez sn ON sv.id = sn.soubory
)
SELECT
    ('soub-' || s.id) as id,
    pom.ident_cely as vazba,
    s.path,
    s.nazev,
    s.mimetype,
    s.rozsah,
    s.size_mb,
    s.sha_512
FROM soubor s
LEFT JOIN pom ON s.vazba = pom.id;
