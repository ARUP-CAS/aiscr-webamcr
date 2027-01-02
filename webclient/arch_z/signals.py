import logging
from typing import Optional

from adb.models import Adb
from arch_z.models import Akce, ArcheologickyZaznam, ExterniOdkaz, ExterniZdroj
from cacheops import invalidate_model
from core.constants import ARCHEOLOGICKY_ZAZNAM_RELATION_TYPE
from core.repository_connector import FedoraTransaction
from cron.tasks import update_single_redis_snapshot
from dj.models import DokumentacniJednotka
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from historie.models import HistorieVazby
from komponenta.models import KomponentaVazby
from projekt.models import Projekt
from xml_generator.models import UPDATE_REDIS_SNAPSHOT, check_if_task_queued

logger = logging.getLogger(__name__)


def invalidate_arch_z_related_models():
    """Zneplatní cache pro modely Akce a Projekt po změně archeologického záznamu."""
    invalidate_model(Akce)
    invalidate_model(Projekt)


@receiver(pre_save, sender=ArcheologickyZaznam, weak=False)
def create_arch_z_vazby(sender, instance, **kwargs):
    """
    Metoda pro vytvoření historických vazeb arch záznamu.

    Metoda se volá pred uložením arch záznamu.

    :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
    :param instance: Instance archeologického záznamu; pokud nemá primární klíč, vytváří se nová vazba na historii.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug("arch_z.signals.create_arch_z_vazby.start")
    if instance.pk is None:
        logger.debug("arch_z.create_arch_z_vazby", extra={"instance": str(instance)})
        hv = HistorieVazby(typ_vazby=ARCHEOLOGICKY_ZAZNAM_RELATION_TYPE)
        hv.save()
        instance.historie = hv
        logger.debug("arch_z.signals.create_arch_z_vazby.created_vazby", extra={"pk": hv.pk})
    logger.debug("arch_z.signals.create_arch_z_vazby.end", extra={"pk": instance.pk})


@receiver(post_save, sender=ArcheologickyZaznam, weak=False)
def create_arch_z_metadata(sender, instance: ArcheologickyZaznam, **kwargs):
    """
    Funkce pro aktualizaci metadat archeologického záznamu.

    :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
    :param instance: Instance archeologického záznamu; při změně přístupnosti nebo stavu se aktualizují metadata navázaných PIAN a ADB záznamů.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug("arch_z.signals.create_arch_z_metadata.start", extra={"pk": instance.pk})

    invalidate_arch_z_related_models()
    fedora_transaction = instance.active_transaction
    if not instance.suppress_signal:
        if instance.initial_pristupnost is not None and instance.pristupnost.id != instance.initial_pristupnost.id:
            for dok_jednotka in instance.dokumentacni_jednotky_akce.all():
                dok_jednotka: DokumentacniJednotka
                if dok_jednotka.pian:
                    initial_pristupnost = dok_jednotka.pian.evaluate_pristupnost_change(
                        instance.initial_pristupnost.id, instance.id
                    )
                    pristupnost = dok_jednotka.pian.evaluate_pristupnost_change(instance.pristupnost.id, instance.id)
                    if initial_pristupnost.id != pristupnost.id and dok_jednotka.pian:
                        logger.debug(
                            "arch_z.signals.create_arch_z_metadata.update_pian_metadata",
                            extra={
                                "pian": dok_jednotka.pian.ident_cely,
                                "initial": initial_pristupnost.pk,
                                "pk": pristupnost.pk,
                            },
                        )
                        dok_jednotka.pian.save_metadata(fedora_transaction)
                if dok_jednotka.has_adb() and (
                    instance.initial_stav != instance.stav or instance.initial_pristupnost != instance.pristupnost
                ):
                    dok_jednotka.adb.save_metadata(fedora_transaction)
        if instance.initial_stav != instance.stav:
            for dj in instance.dokumentacni_jednotky_akce.all():
                dj: DokumentacniJednotka
                if dj.has_adb():
                    adb: Adb = dj.adb
                    adb.save_metadata(fedora_transaction)
        close_transaction = instance.close_active_transaction_when_finished

        def save_metadata(inner_close_transaction=False):
            """
                       Uloží metadata.

                       :param inner_close_transaction: Parametr ``inner_close_transaction`` předává se do volání ``save_metadata()``.
            Výsledek provedené změny nad cílovým objektem.
            """
            try:
                if (
                    instance.akce
                    and instance.akce.projekt
                    and (
                        instance.akce.initial_projekt_id is None
                        or instance.akce.projekt.ident_cely != instance.akce.initial_projekt.ident_cely
                        or instance.initial_pristupnost != instance.pristupnost
                    )
                ):
                    projekt: Projekt = instance.akce.projekt
                    if instance.initial_pristupnost != instance.pristupnost:
                        projekt.set_pristupnost()
                        projekt.active_transaction = fedora_transaction
                        projekt.save()
                    else:
                        projekt.save_metadata(fedora_transaction)
            except (ObjectDoesNotExist, AttributeError) as err:
                logger.debug(
                    "arch_z.signals.create_arch_z_metadata.no_akce",
                    extra={"ident_cely": instance.ident_cely, "error": err},
                )
            instance.save_metadata(fedora_transaction, close_transaction=inner_close_transaction)

        if close_transaction:
            transaction.on_commit(lambda: save_metadata(True))
        else:
            save_metadata()
    logger.debug(
        "arch_z.signals.create_arch_z_metadata.end",
        extra={
            "ident_cely": instance.ident_cely,
            "transaction": fedora_transaction.uid if fedora_transaction else None,
        },
    )


@receiver(post_save, sender=Akce, weak=False)
def update_akce_snapshot(sender, instance: Akce, **kwargs):
    """
    Aktualizuje akce snapshot.

    :param sender: Třída modelu, která vyslala signál (Akce).
    :param instance: Instance akce; spouští aktualizaci Redis snapshotu a při změně projektu aktualizuje metadata projektu.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug("arch_z.signals.update_akce_snapshot.start", extra={"pk": instance.pk})
    if not check_if_task_queued("Akce", instance.pk, "update_single_redis_snapshot"):
        update_single_redis_snapshot.apply_async(["Akce", instance.pk], countdown=UPDATE_REDIS_SNAPSHOT)
    invalidate_arch_z_related_models()
    if not instance.suppress_signal:
        fedora_transaction: Optional[FedoraTransaction, None] = instance.active_transaction
        if (instance.projekt is not None and instance.initial_projekt_id is None) or (
            instance.projekt is not None
            and instance.archeologicky_zaznam.initial_pristupnost != instance.archeologicky_zaznam.pristupnost
        ):
            instance.projekt.save_metadata(fedora_transaction)
        if instance.projekt is None and instance.initial_projekt_id is not None:
            instance.initial_projekt.save_metadata(fedora_transaction)
        if (
            instance.projekt is not None
            and instance.initial_projekt_id is not None
            and instance.projekt.ident_cely != instance.initial_projekt.ident_cely
        ):
            instance.projekt.save_metadata(fedora_transaction)
            instance.initial_projekt.save_metadata(fedora_transaction)
        if instance.close_active_transaction_when_finished:
            transaction.on_commit(fedora_transaction.mark_transaction_as_closed)
    logger.debug("arch_z.signals.update_akce_snapshot.end", extra={"pk": instance.pk})


@receiver(post_save, sender=ExterniOdkaz, weak=False)
def create_externi_odkaz_metadata(sender, instance: ExterniOdkaz, **kwargs):
    """
    Funkce pro aktualizaci metadat externího odkazu.

    :param sender: Třída modelu, která vyslala signál (ExterniOdkaz).
    :param instance: Instance externího odkazu; aktualizuje metadata navázaného archeologického záznamu a externího zdroje.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug("arch_z.signals.create_externi_odkaz_metadata.start", extra={"pk": instance.pk})
    invalidate_arch_z_related_models()
    if not instance.suppress_signal:
        fedora_transaction: FedoraTransaction = instance.active_transaction
        if instance.archeologicky_zaznam is not None:
            instance.archeologicky_zaznam.save_metadata(fedora_transaction)
        if instance.externi_zdroj is not None:
            instance.externi_zdroj.save_metadata(fedora_transaction)
        close_transaction = instance.close_active_transaction_when_finished
        if close_transaction:
            transaction.on_commit(fedora_transaction.mark_transaction_as_closed)
        logger.debug(
            "arch_z.signals.create_externi_odkaz_metadata.end",
            extra={"pk": instance.pk, "transaction": fedora_transaction},
        )


@receiver(pre_delete, sender=ArcheologickyZaznam, weak=False)
def delete_arch_z_repository_container_and_connections(sender, instance: ArcheologickyZaznam, **kwargs):
    """
    Funkce pro aktualizaci metadat archeologického záznamu.

    Maže komponenty dokumentačních jednotek záznamu a jejich vazby.
    Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
    (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

    :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
    :param instance: Instance archeologického záznamu; před smazáním odstraňuje komponenty a jejich vazby dokumentačních jednotek.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug(
        "arch_z.signals.delete_arch_z_repository_container_and_connections.start",
        extra={"ident_cely": instance.ident_cely},
    )
    komponenty_jednotek_vazby = []
    for dj in instance.dokumentacni_jednotky_akce.all():
        dj: DokumentacniJednotka
        dj.suppress_signal = True
        if dj.komponenty:
            komponenty_jednotek_vazby.append(dj.komponenty)
    for komponenta_vazba in komponenty_jednotek_vazby:
        komponenta_vazba: KomponentaVazby
        for item in komponenta_vazba.komponenty.all():
            item.active_transaction = instance.active_transaction
            item.delete()
        komponenta_vazba.suppress_komponenta_signal = True
        komponenta_vazba.delete()
    logger.debug(
        "arch_z.signals.delete_arch_z_repository_container_and_connections.end",
        extra={"ident_cely": instance.ident_cely},
    )


@receiver(post_delete, sender=ArcheologickyZaznam, weak=False)
def delete_arch_z_repository_update_connected_records(sender, instance: ArcheologickyZaznam, **kwargs):
    """
    Po smazání archeologického záznamu aktualizuje metadata projektu a zaznamená smazání v repozitáři.

    Zápisy do Fedory probíhají uvnitř DB transakce, aby chyba Fedory (např. 409 při souběžné práci
    na témže projektu) vedla k rollbacku smazání v DB. Do ``transaction.on_commit`` se odkládá jen
    commit Fedora transakce (#4437).

    :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
    :param instance: Instance smazaného archeologického záznamu; aktualizuje metadata navázaného projektu a zaznamenává smazání v repozitáři.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug(
        "arch_z.signals.delete_arch_z_repository_update_connected_records.start",
        extra={"ident_cely": instance.ident_cely},
    )
    fedora_transaction: FedoraTransaction = instance.active_transaction
    invalidate_arch_z_related_models()
    try:
        if instance.akce and instance.akce.projekt is not None:
            instance.akce.projekt.save_metadata(fedora_transaction)
    except ObjectDoesNotExist as err:
        logger.debug(
            "arch_z.signals.delete_arch_z_repository_container_and_connections.no_akce",
            extra={"ident_cely": instance.ident_cely, "error": err},
        )
    instance.record_deletion(fedora_transaction)
    if instance.close_active_transaction_when_finished:
        transaction.on_commit(fedora_transaction.mark_transaction_as_closed)
    logger.debug(
        "arch_z.signals.delete_arch_z_repository_update_connected_records.end",
        extra={"ident_cely": instance.ident_cely, "transaction": transaction},
    )


@receiver(post_delete, sender=ExterniOdkaz, weak=False)
def delete_externi_odkaz_repository_container(sender, instance: ExterniOdkaz, **kwargs):
    """
    Funkce pro aktualizaci metadat archeologického záznamu.

    :param sender: Třída modelu, která vyslala signál (ExterniOdkaz).
    :param instance: Instance smazaného externího odkazu; aktualizuje metadata navázaného archeologického záznamu a externího zdroje.
    :param kwargs: Dodatečné argumenty předané signálem.
    """
    logger.debug(
        "arch_z.signals.delete_externi_odkaz_repository_container.start",
        extra={"pk": instance.pk, "signal": instance.suppress_signal_arch_z},
    )
    fedora_transaction = instance.active_transaction
    invalidate_model(ExterniZdroj)
    invalidate_arch_z_related_models()
    # Zápisy do Fedory uvnitř DB transakce, aby chyba Fedory vedla k rollbacku smazání (#4437).
    if instance.suppress_signal_arch_z is False and instance.archeologicky_zaznam is not None:
        instance.archeologicky_zaznam.save_metadata(fedora_transaction)
    if instance.externi_zdroj is not None:
        instance.externi_zdroj.save_metadata(fedora_transaction)
    if instance.close_active_transaction_when_finished:
        transaction.on_commit(fedora_transaction.mark_transaction_as_closed)
    logger.debug(
        "arch_z.signals.delete_externi_odkaz_repository_container.end",
        extra={
            "pk": instance.pk,
            "signal": instance.suppress_signal_arch_z,
            "transaction": fedora_transaction.uid,
        },
    )
