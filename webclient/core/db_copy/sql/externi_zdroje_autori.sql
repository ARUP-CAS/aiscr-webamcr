SELECT
    ez.ident_cely as externi_zdroj,
    (SELECT ident_cely FROM osoba os WHERE os.id = eza.autor) as autor,
    eza.poradi
FROM externi_zdroj_autor eza
LEFT JOIN externi_zdroj ez ON eza.externi_zdroj = ez.id;
