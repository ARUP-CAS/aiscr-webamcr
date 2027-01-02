import logging

from arch_z.signals import invalidate_arch_z_related_models
from core.constants import PIAN_NEPOTVRZEN
from core.repository_connector import DryRunFedoraTransaction, FedoraTransaction
from dj.models import DokumentacniJednotka
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver
from heslar.hesla_dynamicka import TYP_DJ_KATASTR
from heslar.models import RuianKatastr
from komponenta.models import Komponenta
from pian.models import Pian, vytvor_pian

logger = logging.getLogger(__name__)


@receiver(post_save, sender=DokumentacniJednotka, weak=False)
def save_dokumentacni_jednotka(sender, instance: DokumentacniJednotka, created, **kwargs):
    """
    Metoda pro vytvoření pianu z katastru arch záznamu.

    Metoda se volá po uložením DJ.

    :param sender: Třída modelu, která signál vyslala.
    :param instance: Ukládaná instance dokumentační jednotky.
    :param created: True pokud byl záznam právě vytvořen, False při aktualizaci.
    :param kwargs: Další parametry signálu.
    """
    logger.debug("dj.signals.save_dokumentacni_jednotka.start", extra={"ident_cely": instance.ident_cely})
    if instance.suppress_signal:
        logger.debug("dj.signals.save_dokumentacni_jednotka.suppress_signal", extra={"ident_cely": instance.ident_cely})
        return
    invalidate_arch_z_related_models()
    fedora_transaction: FedoraTransaction = instance.active_transaction
    close_transaction = instance.close_active_transaction_when_finished
    if created and instance.typ.id == TYP_DJ_KATASTR and instance.pian is None:
        logger.debug("dj.signals.save_dokumentacni_jednotka.not_localized")
        ruian_katastr: RuianKatastr = instance.archeologicky_zaznam.hlavni_katastr
        if ruian_katastr.pian is not None:
            pian = ruian_katastr.pian
            instance.pian = pian
            instance.close_active_transaction_when_finished = False
            instance.save()
            logger.debug(
                "dj.signals.save_dokumentacni_jednotka.finined",
                extra={"pk": instance.pk, "transaction": getattr(fedora_transaction, "uid", None)},
            )
        else:
            try:
                instance.pian = vytvor_pian(ruian_katastr, fedora_transaction)
                instance.close_active_transaction_when_finished = False
                instance.save()
                logger.debug(
                    "dj.signals.save_dokumentacni_jednotka.finined",
                    extra={"pk": instance.pk, "transaction": getattr(fedora_transaction, "uid", None)},
                )
            except Exception as err:
                logger.debug(
                    "dj.signals.save_dokumentacni_jednotka.not_created",
                    extra={"error": err, "transaction": getattr(fedora_transaction, "uid", None)},
                )
    elif instance.pian_id != instance.initial_pian_id:
        logger.debug(
            "dj.signals.save_dokumentacni_jednotka.update_pian",
            extra={
                "pk": instance.initial_pian_id,
                "pian": instance.pian.ident_cely if instance.pian else "None",
                "transaction": fedora_transaction.uid,
            },
        )
        if instance.pian is not None:
            instance.pian.save_metadata(fedora_transaction)
        if instance.initial_pian_id is not None:
            try:
                instance.initial_pian.save_metadata(fedora_transaction)
            except ObjectDoesNotExist:
                logger.debug(
                    "dj.signals.save_dokumentacni_jednotka.initial_pian_not_exists",
                    extra={"transaction": fedora_transaction.uid},
                )
        initial_pian: Pian = instance.initial_pian
        try:
            if initial_pian is not None:
                pian_djs = DokumentacniJednotka.objects.filter(pian=initial_pian)
                if pian_djs.count() < 1 and initial_pian.stav == PIAN_NEPOTVRZEN:
                    logger.debug(
                        "dj.signals.save_dokumentacni_jednotka.delete_initial_pian",
                        extra={"transaction": fedora_transaction.uid, "pian": initial_pian.ident_cely},
                    )
                    if isinstance(fedora_transaction, DryRunFedoraTransaction):
                        # Import: dry-run transakce nesmí zapisovat do Fedory, PIAN smaže import po zpracování
                        # řádku ve vlastní transakci mazání.
                        fedora_transaction.pending_deletions.append(initial_pian)
                    else:
                        initial_pian.active_transaction = fedora_transaction
                        initial_pian.skip_container_check = True
                        initial_pian.delete()
                    instance.initial_pian_id = None
        except ValueError as err:
            logger.debug(
                "dj.signals.save_dokumentacni_jednotka.deleted",
                extra={"transaction": fedora_transaction.uid, "error": err, "ident_cely": instance.ident_cely},
            )

    def arch_z_save_metadata(inner_close_transaction=False):
        """
        Uloží metadata nadřazeného archeologického záznamu v rámci Fedory.

        :param inner_close_transaction: Pokud True, uzavře transakci po uložení metadat.
        """
        instance.archeologicky_zaznam.save_metadata(fedora_transaction)
        if inner_close_transaction:
            transaction.on_commit(fedora_transaction.mark_transaction_as_closed)

    if created or instance.tracker.changed():
        if close_transaction:
            transaction.on_commit(lambda: arch_z_save_metadata(True))
        else:
            arch_z_save_metadata()
    elif close_transaction:
        transaction.on_commit(lambda: fedora_transaction.mark_transaction_as_closed())
    logger.debug(
        "dj.signals.save_dokumentacni_jednotka.end",
        extra={
            "transaction": getattr(fedora_transaction, "uid", None),
            "close_transaction": instance.close_active_transaction_when_finished,
        },
    )


@receiver(pre_delete, sender=DokumentacniJednotka, weak=False)
def pre_delete_dokumentacni_jednotka(sender, instance: DokumentacniJednotka, **kwargs):
    """
    Zpracuje odpojení pianu a jeho případné smazání před smazáním dokumentační jednotky.

    Maže nepotvrzený PIAN (``N-``), který už nepoužívá žádná jiná dokumentační jednotka.
    Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
    (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

    :param sender: Třída modelu, která signál vyslala.
    :param instance: Mazaná instance dokumentační jednotky.
    :param kwargs: Další parametry signálu.
    """
    logger.debug("dj.signals.pre_delete_dokumentacni_jednotka.start", extra={"ident_cely": instance.ident_cely})
    fedora_transaction = instance.active_transaction
    pian: Pian = instance.pian
    instance.save_pian_metadata = False
    if not pian:
        logger.debug("dj.signals.delete_dokumentacni_jednotka.no_pian", extra={"ident_cely": instance.ident_cely})
    else:
        dj_query = DokumentacniJednotka.objects.filter(pian=pian).filter(~Q(ident_cely=instance.ident_cely))
        if pian.ident_cely.startswith("N-") and not dj_query.exists():
            logger.debug(
                "dj.signals.delete_dokumentacni_jednotka.delete",
                extra={"ident_cely": instance.ident_cely, "pian": pian.ident_cely},
            )
            instance.pian = None
            instance.suppress_signal = True
            instance.save()
            instance.suppress_signal = False
            if hasattr(instance, "deleted_by_user") and instance.deleted_by_user is not None:
                pian.deleted_by_user = instance.deleted_by_user
            pian.suppress_signal = True
            pian.record_deletion(fedora_transaction)
            pian.delete()
        else:
            logger.debug(
                "dj.signals.delete_dokumentacni_jednotka.update_pian_metadata",
                extra={"ident_cely": instance.ident_cely, "pian": pian.ident_cely},
            )
            instance.save_pian_metadata = True
            instance.pian = None
            instance.suppress_signal = True
            instance.save()
            instance.suppress_signal = False
    logger.debug("dj.signals.pre_delete_dokumentacni_jednotka.end", extra={"ident_cely": instance.ident_cely})


@receiver(post_delete, sender=DokumentacniJednotka, weak=False)
def delete_dokumentacni_jednotka(sender, instance: DokumentacniJednotka, **kwargs):
    """
    Odstraní dokumentacni jednotka.

    Maže komponenty dokumentační jednotky, jejich objekty, předměty a vazbu; ne při ``suppress_signal``.
    Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
    (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

    :param sender: Třída modelu, která signál vyslala.
    :param instance: Smazaná instance dokumentační jednotky.
    :param kwargs: Další parametry signálu.
    """
    logger.debug("dj.signals.delete_dokumentacni_jednotka.start", extra={"ident_cely": instance.ident_cely})
    if instance.suppress_signal:
        logger.debug(
            "dj.signals.delete_dokumentacni_jednotka.suppress_signal", extra={"ident_cely": instance.ident_cely}
        )
        return
    fedora_transaction = instance.active_transaction
    invalidate_arch_z_related_models()

    if instance.komponenty:
        for komponenta in instance.komponenty.komponenty.all():
            komponenta: Komponenta
            for objekt in komponenta.objekty.all():
                objekt.active_transaction = fedora_transaction
                objekt.delete()
            for predmet in komponenta.predmety.all():
                predmet.active_transaction = fedora_transaction
                predmet.delete()
            komponenta.active_transaction = fedora_transaction
            komponenta.delete()
        instance.komponenty.delete()
    if fedora_transaction:
        # Zápisy do Fedory uvnitř DB transakce, aby chyba Fedory vedla k rollbacku smazání (#4437).
        close_transaction = instance.close_active_transaction_when_finished
        if not instance.suppress_signal_arch_z:
            instance.archeologicky_zaznam.save_metadata(fedora_transaction, skip_container_check=close_transaction)
        if instance.save_pian_metadata:
            instance.initial_pian.save_metadata(fedora_transaction, skip_container_check=close_transaction)
        if close_transaction:
            transaction.on_commit(fedora_transaction.mark_transaction_as_closed)
    logger.debug(
        "dj.signals.delete_dokumentacni_jednotka.end",
        extra={"ident_cely": instance.ident_cely, "transaction": getattr(fedora_transaction, "uid", None)},
    )
