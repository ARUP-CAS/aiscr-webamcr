PAS tasks
=========

Modul tasks.

.. py:currentmodule:: pas.tasks

Funkce
------

.. py:function:: skryt_igsn_po_presunu(self, pk, puvodni_ident, puvodni_igsn)

   Skryje v DataCite IGSN, které nález měl před přesunem do jiného projektu.

   Úloha se zařazuje po commitu přesunu. Nález se načítá podle primárního klíče, takže funguje i po dalším přesunu.
   Pokud nález už neexistuje, nebo se uvolněný původní ident mezitím znovu použil pro jiný nález (záznam v DataCite
   se adresuje identem a patří už jinému nálezu), nic se nemění a zaloguje se chyba pro ruční úklid
   (``pas.tasks.skryt_igsn_po_presunu.skipped``). Při chybě DataCite se úloha opakuje s rostoucí prodlevou;
   po vyčerpání pokusů se zaloguje chyba (``pas.tasks.skryt_igsn_po_presunu.failed``) s původním identem a IGSN.

   :param pk: Primární klíč přesunutého nálezu.
   :param puvodni_ident: Ident nálezu před přesunem, pod kterým je záznam v DataCite.
   :param puvodni_igsn: IGSN, které nález měl před přesunem.
