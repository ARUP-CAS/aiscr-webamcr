SELECT
    'vedo-' || av.id as id,
    az.ident_cely as akce,
    (SELECT ident_cely FROM osoba os WHERE os.id = av.vedouci) as vedouci,
    (SELECT ident_cely FROM organizace org WHERE org.id = av.organizace) as organizace
FROM akce_vedouci av
LEFT JOIN archeologicky_zaznam az ON av.akce = az.id;
