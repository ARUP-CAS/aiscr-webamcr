SELECT
    t.prihlaseni_datum_cas,
    t.uzivatel,
    l1.email AS uzivatel_pom,
    t.ip_adresa
FROM uzivatele_log_prihlaseni t
LEFT JOIN uzivatele l1 ON l1.ident_cely = t.uzivatel;
