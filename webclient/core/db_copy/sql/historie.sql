WITH pom AS (
    SELECT
        hv.id,
        pr.ident_cely
    FROM historie_vazby hv
    JOIN projekt pr ON hv.id = pr.historie
    UNION
    SELECT
        hv.id,
        az.ident_cely
    FROM historie_vazby hv
    JOIN archeologicky_zaznam az ON hv.id = az.historie
    UNION
    SELECT
        hv.id,
        d.ident_cely
    FROM historie_vazby hv
    JOIN dokument d ON hv.id = d.historie
    UNION
    SELECT
        hv.id,
        ('soub-' || s.id) as ident_cely
    FROM historie_vazby hv
    JOIN soubor s ON hv.id = s.historie
    UNION
    SELECT
        hv.id,
        ez.ident_cely
    FROM historie_vazby hv
    JOIN externi_zdroj ez ON hv.id = ez.historie
    UNION
    SELECT
        hv.id,
        pi.ident_cely
    FROM historie_vazby hv
    JOIN pian pi ON hv.id = pi.historie
    UNION
    SELECT
        hv.id,
        sn.ident_cely
    FROM historie_vazby hv
    JOIN samostatny_nalez sn ON hv.id = sn.historie
    UNION
    SELECT
        hv.id,
        u.ident_cely
    FROM historie_vazby hv
    JOIN auth_user u ON hv.id = u.historie
    UNION
    SELECT
        hv.id,
        ('spol-' || sp.id) as ident_cely
    FROM historie_vazby hv
    JOIN uzivatel_spoluprace sp ON hv.id = sp.historie
)
SELECT
    ('hist-' || h.id) as id,
    pom.ident_cely as vazba,
    h.datum_zmeny,
    (SELECT ident_cely FROM auth_user u WHERE u.id = h.uzivatel) as uzivatel,
    h.typ_zmeny,
    h.poznamka
FROM historie h
LEFT JOIN pom ON h.vazba = pom.id;
