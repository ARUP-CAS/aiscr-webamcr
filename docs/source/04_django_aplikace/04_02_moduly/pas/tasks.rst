PAS tasks
=========

Modul tasks.

Funkce
------

.. py:function:: skryt_igsn_po_presunu(self, novy_ident, puvodni_ident, puvodni_igsn)

   Skryje v DataCite IGSN, které nález měl před přesunem do jiného projektu.

   Úloha se zařazuje po commitu přesunu. Při chybě (např. nedostupný DataCite) se opakuje s rostoucí prodlevou;
   po vyčerpání pokusů se zaloguje chyba (``pas.tasks.skryt_igsn_po_presunu.failed``) s původním identem a IGSN,
   aby šlo záznam v DataCite skrýt ručně.

   :param novy_ident: Aktuální ident přesunutého nálezu (podle něj se nález načte z DB).
   :param puvodni_ident: Ident nálezu před přesunem, pod kterým je záznam v DataCite.
   :param puvodni_igsn: IGSN, které nález měl před přesunem.
