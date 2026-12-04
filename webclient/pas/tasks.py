import logging

from celery import shared_task
from pas.models import SamostatnyNalez

logger = logging.getLogger(__name__)

#: Maximální počet opakování skrytí IGSN v DataCite; mezi pokusy se čeká 1, 2, 4 ... minut (nejvýše hodinu).
IGSN_SKRYTI_MAX_OPAKOVANI = 8


@shared_task(bind=True, max_retries=IGSN_SKRYTI_MAX_OPAKOVANI)
def skryt_igsn_po_presunu(self, novy_ident, puvodni_ident, puvodni_igsn):
    """
    Skryje v DataCite IGSN, které nález měl před přesunem do jiného projektu.

    Úloha se zařazuje po commitu přesunu. Při chybě (např. nedostupný DataCite) se opakuje s rostoucí prodlevou;
    po vyčerpání pokusů se zaloguje chyba (``pas.tasks.skryt_igsn_po_presunu.failed``) s původním identem a IGSN,
    aby šlo záznam v DataCite skrýt ručně.

    :param novy_ident: Aktuální ident přesunutého nálezu (podle něj se nález načte z DB).
    :param puvodni_ident: Ident nálezu před přesunem, pod kterým je záznam v DataCite.
    :param puvodni_igsn: IGSN, které nález měl před přesunem.
    """
    try:
        nalez = SamostatnyNalez.objects.get(ident_cely=novy_ident)
        # Záznam v DataCite se adresuje původním identem; objekt se nikdy neukládá.
        nalez.ident_cely = puvodni_ident
        nalez.igsn = puvodni_igsn
        nalez.active_transaction = None
        nalez.igsn_delete()
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.error(
                "pas.tasks.skryt_igsn_po_presunu.failed",
                extra={"ident_cely": novy_ident, "puvodni_ident": puvodni_ident, "igsn": puvodni_igsn},
                exc_info=True,
            )
            raise
        raise self.retry(exc=exc, countdown=min(60 * 2**self.request.retries, 3600))
