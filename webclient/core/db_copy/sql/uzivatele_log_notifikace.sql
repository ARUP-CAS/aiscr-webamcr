SELECT
    un.created_at,
    n.ident_cely as notifikace,
    un.receiver_address,
    u.ident_cely as uzivatel
FROM notifikace_log un
LEFT JOIN auth_user u ON u.id = un.user_id
LEFT JOIN notifikace_typ n ON n.id = un.notification_type_id;
