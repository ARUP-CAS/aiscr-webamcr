SELECT
    u.ident_cely as uzivatel,
    o.name as skupina
FROM auth_user_groups uo
LEFT JOIN auth_user u ON u.id = uo.user_id
LEFT JOIN auth_group o ON o.id = uo.group_id;
