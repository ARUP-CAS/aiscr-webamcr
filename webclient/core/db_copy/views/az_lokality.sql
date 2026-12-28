SELECT
    t.ident_cely,
    t.igsn,
    t.stav,
    t.pristupnost,
    l1.heslo AS pristupnost_pom,
    t.hlavni_katastr,
    l2.nazev AS hlavni_katastr_pom,
    t.nazev,
    t.uzivatelske_oznaceni,
    t.typ_lokality,
    l3.heslo AS typ_lokality_pom,
    t.druh,
    l4.heslo AS druh_pom,
    t.zachovalost,
    l5.heslo AS zachovalost_pom,
    t.jistota,
    l6.heslo AS jistota_pom,
    t.popis,
    t.poznamka
FROM az_lokality t
LEFT JOIN heslar l1 ON l1.ident_cely = t.pristupnost
LEFT JOIN ruian_katastr l2 ON l2.kod = t.hlavni_katastr
LEFT JOIN heslar l3 ON l3.ident_cely = t.typ_lokality
LEFT JOIN heslar l4 ON l4.ident_cely = t.druh
LEFT JOIN heslar l5 ON l5.ident_cely = t.zachovalost
LEFT JOIN heslar l6 ON l6.ident_cely = t.jistota;
