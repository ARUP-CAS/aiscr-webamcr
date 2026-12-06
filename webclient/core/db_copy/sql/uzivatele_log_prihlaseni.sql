SELECT
    up.prihlaseni_datum_cas,
    u.ident_cely as uzivatel,
    up.ip_adresa
FROM uzivatel_uzivatelprihlasenilog up
LEFT JOIN auth_user u ON u.id = up.user_id;
