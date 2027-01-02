Administrace
============

Administrace se nachází na URL ``/admin``.

Obsahuje následující položky:

1. Autentizace a autorizace
2. Autentizační token
3. Asynchronní úlohy (``Celery``)
4. Aplikace ``Core``
5. Aplikace ``Dokument``
6. Aplikace ``Heslar``
7. Naplánované úlohy
8. Aplikace ``Uzivatel``
9. Správa repozitáře
10. Správa PID
11. Hromadný import
12. Rosetta (překlady)

Autentizace a autorizace
-------------------------

Obsahují hlavní a pomocné role, které mohou být přiřazeny uživatelům.

Autentizační token
------------------

Správa autentizačních tokenů pro API.

Asynchronní úlohy (``Celery``)
------------------------------

Přehled a správa asynchronních úloh běžících v systému.

Aplikace ``Core``
-----------------

Odstávky systému
~~~~~~~~~~~~~~~~

Obsahuje nastavení plánované odstávky systému.

Záznam obsahuje:

* Od kdy se má zobrazovat informativní hláška na portálu
* Na kdy je odstavka plánována (hodinu před ní se zakáže přihlašování (text je nastavován v Translations) a začne uživatele automaticky odhlašovat)
* Status jestli je odstavka aktivní/neaktivní
* CS a EN texty pro zobrazení přihlášenému uživateli
* CS a EN texty v případě odstavky pro login page a pro oznámení samostatně
* CS a EN texty pro zobrazení o blížící se odstávce

Aplikace Dokument
-----------------

Obsahuje správu záznamů modelu ``Lety``.

Aplikace Heslar
---------------

Umožňuje spravovat záznamy následujících modelů:

- ``Heslar``
- ``HeslarDatace``
- ``HeslarDokumentTypMaterial``
- ``HeslarHierarchie``
- ``HeslarNazev``
- ``HeslarOdkaz``
- ``RuianKatastr``
- ``RuianKraj``
- ``RuianOkres``

Naplánované úlohy
-----------------

Správa naplánovaných úloh a cronů v systému pomocí Celery.

Clocked
~~~~~~~

Definice jednorázvových úloh spuštěných v konkrétní čas.

* Možnost přidat nový záznam
* Možnost upravit existující záznam

Crontabs
~~~~~~~~

Definice opakujících se úloh podle cron syntaxe (minuta, hodina, den v měsíci, měsíc, den v týdnu).

* Možnost přidat nový záznam
* Možnost upravit existující záznam

Intervals
~~~~~~~~~

Definice úloh opakujících se v pravidelných intervalech (každých X sekund/minut/hodin/dní).

* Možnost přidat nový záznam
* Možnost upravit existující záznam

Periodic tasks
~~~~~~~~~~~~~~

Správa periodických úloh, které kombinují task (úlohu) s časovým plánem (Clocked, Crontabs, Intervals nebo Solar events).

* Možnost přidat nový záznam
* Možnost upravit existující záznam

Solar events
~~~~~~~~~~~~

Definice úloh spouštěných podle slunečních událostí (východ slunce, západ slunce, atd.).

Aplikace Uzivatel
-----------------

Umožňuje spravovat záznamy následujících modelů:

- ``AuthUser``
- ``Organizace``
- ``Osoba``

Users
~~~~~

* Obsahují data z DB tabulky ``auth_user``
* Na listu je možné filtrovat podle ``is_staff``, ``is_active``, ``organizace`` a přiděleného oprávnění
* Hodnota ``is_staff`` společně s rolí ``Administrátor`` určuje, zda má uživatel přístup do administrátorského rozhraní
* Hodnota ``is_active`` značí, zda je uživatel aktivní (může se přihlásit)

Organizace a jejich hierarchie
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Organizace tvoří hierarchii prostřednictvím pole ``soucast``. Při přidání, změně nebo
smazání organizace v administraci jsou tyto operace zakázány, pokud Redis potvrzuje fázi
``importing`` hromadného importu. Ve fázích validace a čekání na schválení se toto omezení
neuplatňuje. Pokud stav importu nelze v Redis ověřit, změny se z bezpečnostních důvodů také
zakážou a do logu se zapíše chyba.

Vlastnická oprávnění archeologů zahrnují jejich organizaci a její potomky. Výsledek
vyhledání podstromu se cacheuje v instanci uživatele; po uložení změny organizace přes
model se při dalším přístupu obnoví.
Pokud podstrom obsahuje cyklus, systém jej zaloguje a při procházení přeskočí vazby tvořící
cyklus. Oprávnění tak zahrne bezpečné větve dostupné mimo cyklus, ale nepovolí přístup přes
cyklické vazby.

Před importem se kontrolují dopředné reference a cykly vznikající na změněných vztazích
organizací a jejich dosažitelných předcích; nesouvisející historické cykly import
neblokují. Prázdná hodnota ``soucast`` umožňuje vztah odstranit a cyklus opravit.
Pokud dávka obsahuje organizační záznamy, při závěrečném úklidu po importní fázi se navíc
provede diagnostická kontrola celé hierarchie, a to i po chybě nebo rollbacku. Nalezené
cykly se pouze zapíší do logu s ID úlohy a nemění výsledek importu; případná chyba této
kontroly rovněž nezastaví závěrečný úklid.


Správa repozitáře
-----------------

Obsahuje možnost hromadné aktualizace metadat ukládaných v repozitáři Fedora. Jako vstup slouží CSV soubor s identifikátory záznamů.

Správa PID
----------

Obsahuje možnost hromadné změny DOI a IGSN. Jako vstup slouží CSV soubor s identifikátory záznamů.

Hromadný import
---------------

Nastavení importu popisuje :doc:`../04_django_aplikace/04_01_core/settings`.

Každý záznam historie (model ``Historie``) popisuje jednu změnu záznamu: typ změny
(``typ_zmeny``), uživatele (``uzivatel``) a datum a čas, kdy ke změně došlo (``datum_zmeny``).
Při změně v aplikaci se datum vyplní automaticky aktuálním časem; při importu historie se
převezme ze sloupce ``datum_zmeny`` v CSV souboru, například ``2026-05-31 13:45:59``.

.. warning::

   Naplánované úlohy pracují s importovaným datem změny stejně jako s datem změny provedené
   v aplikaci. Staré datum proto může vést k nevratné změně hned při nejbližším spuštění úlohy
   po importu. Import na to neupozorní; data je potřeba zkontrolovat při přípravě dávky.

Podle stáří záznamu v historii se řídí tyto úlohy:

* ``delete_unsubmited_projects`` smaže projekt ve stavu -1, který má v historii jakýkoli záznam
  starší než 12 hodin
* ``delete_personal_data_canceled_projects`` u zrušeného projektu přepíše údaje oznamovatele
  (kromě jeho jména nebo označení) a odstraní projektovou dokumentaci, pokud od posledního
  zrušení uplynul více než rok
* ``cancel_old_projects`` zruší záchranný projekt ve stavu P1, který byl zapsán nebo jehož oznámení
  bylo schváleno před více než třemi lety, pokud je jeho plánované zahájení více než rok v minulosti
* ``delete_reporter_data_ten_years`` u záchranného projektu smaže oznamovatele a odstraní
  projektovou dokumentaci, pokud byl projekt zapsán nebo jeho oznámení schváleno před více než
  deseti lety

.. _rosetta-catalog-publications:

Rosetta (Translations)
----------------------

* Přechod do části aplikace kde je možné upravovat překlady jednotlivých textových klíčů používaných v aplikaci
* Obsahuje samostatný soubor s definicí pro každý jazyk aplikace
* Po kliknutí na soubor jazyka se zobrazí editovací tabulka v které je možné editovat překlad
* Po uložení překladu se automaticky pregenerují soubory pro překlad, které používá aplikace
* Překlady je možné exportovat ve formátu PO. Do hlavního zapisovatelného runtime katalogu
  ``django.po`` zvoleného jazyka lze importovat soubor ``.po`` o velikosti od 1000 B do 10 MiB včetně.
  Import nejdřív připraví zálohu původního souboru, nový ``.po`` i ``.mo`` a teprve pak je jednotlivě
  nahradí. Chyba při přípravě ponechá oba katalogy i seznam záloh beze změny. Každý soubor se nahradí
  v jednom kroku, takže aplikace nenačte rozepsaný soubor z tohoto importu
* Náhrada katalogů netvoří společnou transakci. Při chybě během přejmenování může zůstat zveřejněná
  záloha nebo nové ``.po`` s původním ``.mo``; aplikace pak překládá podle původního ``.mo``.
  Import zobrazí chybu a odstraní zbývající dočasné soubory. Automatická obnova při ukončení procesu
  není zaručena
* Záložní katalog lze v Rosettě zobrazit a stáhnout. Pro obnovu vyjměte ``.po`` ze staženého archivu ZIP
  a importujte jej do hlavního runtime katalogu stejného jazyka. Import přitom zkompiluje ``django.mo``
* Pokud Rosetta katalog uloží a zveřejnění revize selže, běžící procesy mohou dál používat dříve
  načtené překlady. Po odstranění příčiny stáhněte uložený hlavní katalog v Rosettě, vyjměte
  ``.po`` ze staženého archivu ZIP a importujte jej zpět do hlavního katalogu stejného jazyka.
  Import zveřejní novou revizi i se stejným obsahem
* Pokud se při nasazení nainstalují katalogy obou jazyků a selže až zápis revize, webový kontejner
  zapíše varování a spustí se s nainstalovanými katalogy. Již běžící procesy mohou dál používat
  předchozí překlady. Po odstranění příčiny zopakujte nasazení, aby se revize zveřejnila
* Po ručním nahrazení zkompilovaného katalogu na sdíleném svazku znovu nasaďte AMČR. Trvalou změnu
  nejdřív přeneste do příslušného souboru ``django.po`` v repozitáři (viz :doc:`preklady`)
* Úspěšný import, uložení změněných překladů v Rosettě a běžné nasazení zveřejní revizi překladů na
  runtime volume ``/vol/web/locale``. Master uWSGI při změně upozorní všechny webové workery. Worker ověří revizi
  po doručení oznámení a také při startu před obsluhou prvního požadavku. Záložní časovač zachytí
  zmeškané oznámení i v nečinném workeru. HTTP požadavky používají již načtené překlady
* Proces Celery ověřuje revizi před úlohou, jakmile od předchozí kontroly uplyne nastavený interval.
  Soubory katalogů ověřují webové workery i Celery až při pokusu o převzetí revize. Při prvním
  nasazení tohoto mechanismu aktualizujte také služby Celery. Aktualizace webu a proxy pomocí
  ``prod_deploy.sh -u`` služby Celery nepokrývá (viz
  `ARUP-CAS/aiscr-webamcr#4541 <https://github.com/ARUP-CAS/aiscr-webamcr/issues/4541>`_).
  Při návratu ke starší verzi nasaďte společně web a služby Celery z cílové verze. Po návratu
  samotného webu mohou služby Celery dál používat dříve načtené překlady
* Při chybě čtení revize, chybějícím katalogu nebo zjištěné změně během načítání proces ponechá dříve
  načtené překlady. Kontrola revize a metadat katalogů před načtením a po něm pomáhá odhalit souběžný
  zápis. Katalogy se stále nahrazují jednotlivě
* Pro stejnou neúspěšnou revizi proces zapíše jedno varování a nové načtení zkusí nejdříve za pět
  minut při další způsobilé kontrole. Nově zveřejněnou revizi může převzít dříve po oznámení uWSGI,
  při záložní kontrole nebo před způsobilou úlohou Celery. Při chybě zjišťování metadat záznamu
  proces znovu prověří záznam při další způsobilé kontrole.
  Přechodná chyba načítání se tedy může zotavit i bez dalšího zápisu. Na starším svazku bez záznamu
  revize zůstává až do první publikace běžné načítání překladů Djangem
* Katalogy Djanga a knihoven třetích stran, které Rosetta také zobrazuje, jsou součástí image; jejich
  změna se projeví až s novou image
* Úprava provedená v běžící aplikaci platí jen do dalšího nasazení nebo restartu webového kontejneru,
  kdy katalogy nahradí obsah z repozitáře (postup přenosu úpravy do repozitáře popisuje
  :doc:`preklady`)
* Nastavení ``TRANSLATION_CATALOG_CHECK_INTERVAL`` určuje interval záložní kontroly uWSGI a minimální
  odstup mezi kontrolami Celery. Výchozí hodnota je 60 sekund. Při hodnotě ``0`` Celery kontroluje
  revizi před každou úlohou a uWSGI zachová záložní interval 60 sekund. Oznámení uWSGI se zpracují
  nezávisle na intervalu. Hodnota ``None`` vypne automatické převzetí a Django načte překlady při
  jejich prvním použití. Změna nastavení vyžaduje doručení konfigurace do procesů. Nastavení nemá
  vlastní proměnnou prostředí
* Akce pro restart aplikace zůstává k dispozici jako záložní možnost pro okamžité projevení změn ve webové
  aplikaci
