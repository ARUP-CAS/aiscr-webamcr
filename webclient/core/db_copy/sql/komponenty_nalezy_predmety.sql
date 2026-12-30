SELECT
    'nalp-' || nlp.id as id,
    k.ident_cely as komponenta,
    (SELECT ident_cely FROM heslar h WHERE h.id = nlp.druh) as druh,
    (SELECT ident_cely FROM heslar h WHERE h.id = nlp.specifikace) as specifikace,
    nlp.pocet,
    nlp.poznamka
FROM nalez_predmet nlp
LEFT JOIN komponenta k ON nlp.komponenta = k.id;
