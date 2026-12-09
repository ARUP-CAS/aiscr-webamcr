import logging

from celery import shared_task
from pas.models import SamostatnyNalez

logger = logging.getLogger(__name__)

#: Maximální počet opakování skrytí IGSN v DataCite; mezi pokusy se čeká 1, 2, 4 ... minut (nejvýše hodinu).
IGSN_SKRYTI_MAX_OPAKOVANI = 8


@shared_task(bind=True, max_retries=IGSN_SKRYTI_MAX_OPAKOVANI)
def skryt_igsn_po_presunu(self, pk, puvodni_ident, puvodni_igsn):
    """
    Skryje v DataCite IGSN, které nález měl před přesunem do jiného projektu.

    Úloha se zařazuje po commitu přesunu. Nález se načítá podle primárního klíče, takže funguje i po dalším přesunu.
    Pokud nález už neexistuje, nebo se uvolněný původní ident mezitím znovu použil pro jiný nález (záznam v DataCite
    se adresuje identem a patří už jinému nálezu), nic se nemění a zaloguje se chyba pro ruční úklid
    (``pas.tasks.skryt_igsn_po_presunu.skipped``). Při chybě DataCite se úloha opakuje s rostoucí prodlevou;
    po vyčerpání pokusů se zaloguje chyba (``pas.tasks.skryt_igsn_po_presunu.failed``) s původním identem a IGSN.

    :param pk: Primární klíč přesunutého nálezu.
    :param puvodni_ident: Ident nálezu před přesunem, pod kterým je záznam v DataCite.
    :param puvodni_igsn: IGSN, které nález měl před přesunem.
    """
    extra = {"pk": pk, "puvodni_ident": puvodni_ident, "igsn": puvodni_igsn}
    try:
        nalez = SamostatnyNalez.objects.filter(pk=pk).first()
        if nalez is None or SamostatnyNalez.objects.filter(ident_cely=puvodni_ident).exists():
            logger.error("pas.tasks.skryt_igsn_po_presunu.skipped", extra=extra)
            return
        # Záznam v DataCite se adresuje původním identem; objekt se nikdy neukládá.
        nalez.ident_cely = puvodni_ident
        nalez.igsn = puvodni_igsn
        nalez.active_transaction = None
        nalez.igsn_delete()
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.error("pas.tasks.skryt_igsn_po_presunu.failed", extra=extra, exc_info=True)
            raise
        raise self.retry(exc=exc, countdown=min(60 * 2**self.request.retries, 3600))
