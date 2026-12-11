SELECT
    t.ident_cely,
    t.first_name,
    t.last_name,
    t.email,
    t.telefon,
    t.osoba,
    l1.vypis_cely AS osoba_pom,
    t.orcid,
    t.organizace,
    l2.nazev_zkraceny AS organizace_pom,
    t.jazyk,
    t.is_active,
    t.is_staff,
    t.is_superuser,
    t.date_joined,
    t.last_login
FROM uzivatele t
LEFT JOIN osoby l1 ON l1.ident_cely = t.osoba
LEFT JOIN organizace l2 ON l2.ident_cely = t.organizace;
