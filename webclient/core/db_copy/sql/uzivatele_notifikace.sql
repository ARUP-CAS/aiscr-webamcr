SELECT
    u.ident_cely as uzivatel,
    n.ident_cely as notifikace
FROM auth_user_notifikace_typ un
LEFT JOIN auth_user u ON u.id = un.user_id
LEFT JOIN notifikace_typ n ON n.id = un.usernotificationtype_id;
