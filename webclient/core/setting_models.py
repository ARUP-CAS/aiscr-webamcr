import logging

from django.db import models
from django.utils.translation import gettext_lazy as _
from django_prometheus.models import ExportModelOperationsMixin

logger = logging.getLogger(__name__)


class CustomAdminSettings(ExportModelOperationsMixin("custom_admin_settings"), models.Model):
    """Implementuje komponentu ``CustomAdminSettings`` v rámci aplikace."""

    item_group = models.CharField(max_length=100)
    item_id = models.CharField(max_length=100)
    value = models.TextField()

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        verbose_name = _("core.model.CustomAdminSettings.modelTitle.label")
        verbose_name_plural = _("core.model.CustomAdminSettings.modelTitles.label")

    def clean(self):
        """
        Ověří konzistenci hodnoty nastavení před validací formuláře a uložením.

        Pro skupinu ``pas_api`` deleguje validaci na helper v aplikaci PAS, aby se stejná
        pravidla používala v administraci i za běhu API. Nastavení importu ověřuje
        ``core.import_settings.validate_import_setting``. Pro skupinu ``db_copy`` ověří nastavení
        kopie DB a odmítne hodnotu obsahující heslo.

        :raises ValidationError: Pokud hodnota nastavení neodpovídá očekávanému formátu.
        """
        super().clean()
        from core.import_settings import validate_import_setting

        validate_import_setting(self)
        from core.db_copy.config import validate_custom_admin_setting as validate_db_copy_setting
        from core.news_feed_config import validate_news_feed_setting

        validate_news_feed_setting(self)
        validate_db_copy_setting(self)
        from api.views import PasApiPermissionMixin

        PasApiPermissionMixin.validate_custom_admin_setting(self)
