WITH pom AS (
    SELECT
        up.id,
        (SELECT 'ruian-' || kod FROM ruian_katastr kat WHERE kat.id = up.object_id) as ruian
    FROM notifikace_projekty_pes up
    WHERE up.content_type_id = (SELECT ct.id FROM django_content_type ct WHERE ct.model = 'ruiankatastr')
    UNION
    SELECT
        up.id,
        (SELECT 'ruian-' || kod FROM ruian_okres kat WHERE kat.id = up.object_id) as ruian
    FROM notifikace_projekty_pes up
    WHERE up.content_type_id = (SELECT ct.id FROM django_content_type ct WHERE ct.model = 'ruianokres')
    UNION
    SELECT
        up.id,
        (SELECT 'ruian-' || kod FROM ruian_kraj kat WHERE kat.id = up.object_id) as ruian
    FROM notifikace_projekty_pes up
    WHERE up.content_type_id = (SELECT ct.id FROM django_content_type ct WHERE ct.model = 'ruiankraj')
)
SELECT
    u.ident_cely as uzivatel,
    pom.ruian
FROM notifikace_projekty_pes up
LEFT JOIN auth_user u ON u.id = up.user_id
LEFT JOIN pom ON up.id = pom.id;
