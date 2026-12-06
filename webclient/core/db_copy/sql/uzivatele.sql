SELECT
    u.ident_cely,
    u.first_name,
    u.last_name,
    u.email,
    u.telefon,
    (SELECT ident_cely FROM osoba os WHERE os.id = u.osoba) as osoba,
    u.orcid,
    (SELECT ident_cely FROM organizace org WHERE org.id = u.organizace) as organizace,
    u.jazyk,
    u.is_active,
    u.is_staff,
    u.is_superuser,
    u.date_joined,
    u.last_login
FROM auth_user u;
