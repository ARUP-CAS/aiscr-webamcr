SELECT
    pi.ident_cely,
    pi.stav,
    (SELECT ident_cely FROM heslar h WHERE h.id = pi.typ) as typ,
    (SELECT ident_cely FROM heslar h WHERE h.id = pi.presnost) as presnost,
    (SELECT cislo FROM kladyzm zm WHERE zm.gid = pi.zm10) as zm10,
    (SELECT cislo FROM kladyzm zm WHERE zm.gid = pi.zm50) as zm50,
    pi.geom_system,
    ST_asText(pi.geom) as geom,
    ST_asText(pi.geom_sjtsk) as geom_sjtsk
FROM pian pi;
