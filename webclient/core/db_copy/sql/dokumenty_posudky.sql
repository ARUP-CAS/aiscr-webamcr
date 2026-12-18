SELECT
    d.ident_cely as dokument,
    (SELECT ident_cely FROM heslar h WHERE h.id = dp.posudek) as posudek
FROM dokument_posudek dp
LEFT JOIN dokument d ON dp.dokument = d.id;
