SELECT
    ez.ident_cely as externi_zdroj,
    (SELECT ident_cely FROM osoba os WHERE os.id = eze.editor) as editor,
    eze.poradi
FROM externi_zdroj_editor eze
LEFT JOIN externi_zdroj ez ON eze.externi_zdroj = ez.id;
