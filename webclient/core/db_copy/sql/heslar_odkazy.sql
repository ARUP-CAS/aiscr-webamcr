SELECT
    'hodk-' || ho.id as id,
    h.ident_cely as heslo,
    ho.zdroj,
    ho.nazev_kodu,
    ho.kod,
    ho.uri,
    ho.scheme_uri,
    ho.skos_mapping_relation
FROM heslar_odkaz ho
LEFT JOIN heslar h ON ho.heslo = h.id;
