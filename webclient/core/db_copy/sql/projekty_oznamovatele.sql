SELECT
    pr.ident_cely as projekt,
    o.oznamovatel,
    o.odpovedna_osoba,
    o.adresa,
    o.telefon,
    o.email,
    o.poznamka
FROM oznamovatel o
LEFT JOIN projekt pr ON o.projekt = pr.id;
