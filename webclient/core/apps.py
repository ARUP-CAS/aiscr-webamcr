from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class AmcrAdminConfig(AdminConfig):
    """Vlastní konfigurace admin aplikace s přizpůsobeným admin site."""

    default_site = "core.admin_sites.AmcrCustomAdminSite"


class CoreConfig(AppConfig):
    """Implementuje komponentu ``CoreConfig`` v rámci aplikace."""

    name = "core"

    def ready(self):
        """
        Registruje signály modulu core, připojí kontrolu překladových katalogů a nastaví limit dekompresní bomby.

        Kromě signálů modelů připojí kontrolu runtime překladových katalogů na signál Celery
        ``task_prerun``, aby úlohy překládaly podle aktuálních katalogů bez restartu workeru.

        Výchozí ``Image.MAX_IMAGE_PIXELS`` (cca 89 Mpx; Pillow varuje nad ním a odmítá nad dvojnásobkem) by
        odmítl i fotografie ze současných telefonů. Limit se proto sjednotí s prahem pro generování náhledů
        :data:`core.image_dimensions.MAX_THUMBNAIL_PIXELS`: obrázek do něj se dekóduje bez varování a odmítne se až
        nad dvojnásobkem. Větší obrázky se pro náhled stejně nedekódují (použije se ikona).
        """
        super(CoreConfig, self).ready()
        from core.image_dimensions import MAX_THUMBNAIL_PIXELS
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = MAX_THUMBNAIL_PIXELS
        # noinspection PyUnresolvedReferences
        import core.signals
        from core.translation import connect_translation_catalog_signals

        connect_translation_catalog_signals()
