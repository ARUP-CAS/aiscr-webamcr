WITH pom AS (
    SELECT
        kv.id,
        dj.ident_cely
    FROM komponenta_vazby kv
    JOIN dokumentacni_jednotka dj ON kv.id = dj.komponenty
    UNION
    SELECT
        kv.id,
        dc.ident_cely
    FROM komponenta_vazby kv
    JOIN dokument_cast dc ON kv.id = dc.komponenty
)
SELECT
    k.ident_cely,
    pom.ident_cely as vazba,
    (SELECT ident_cely FROM heslar h WHERE h.id = k.obdobi) as obdobi,
    k.jistota,
    k.presna_datace,
    (SELECT ident_cely FROM heslar h WHERE h.id = k.areal) as areal,
    k.poznamka
FROM komponenta k
LEFT JOIN pom ON k.komponenta_vazby = pom.id;
