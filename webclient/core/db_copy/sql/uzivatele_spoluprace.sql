SELECT
    'spol-' || us.id as id,
    us.stav,
    u1.ident_cely as vedouci,
    u2.ident_cely as spolupracovnik
FROM uzivatel_spoluprace us
LEFT JOIN auth_user u1 ON us.vedouci = u1.id
LEFT JOIN auth_user u2 ON us.spolupracovnik = u2.id;
