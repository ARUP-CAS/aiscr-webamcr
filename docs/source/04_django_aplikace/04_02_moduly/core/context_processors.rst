CORE context_processors
=======================

Modul context_processors.

.. py:currentmodule:: core.context_processors

Funkce
------

.. py:function:: constants_import(request)

   Automatický import stavov projektú do kontextu všech template.

   :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

   :return: Vrací proměnná ``constants_dict``.

.. py:function:: digi_links_from_settings(request)

   Automatický import linkov na digitálni archiv zo settings do kontextov všech template.

   :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

   :return: Vrací výsledek volání ``getattr()``.

.. py:function:: app_version_url(version)

   Vrátí odkaz na zdroj verze nasazené aplikace.

   Verze ve tvaru vydání (``X.Y.Z`` s volitelnou příponou) odkazuje na tag vydání ``v<verze>`` na GitHubu.
   Verze, která je hashem commitu nebo jím za posledním ``_`` končí (volitelně s příponou
   ``_with_uncommitted``), odkazuje na tento commit. Jiná verze odkaz nemá.

   :param version: Verze nasazeného obrazu bez okolních mezer; prázdný řetězec znamená neznámou verzi.

   :return: URL tagu vydání nebo commitu v repozitáři aplikace, ``None`` pro prázdnou verzi a verzi jiného tvaru.

.. py:function:: app_version(request)

   Předá šablonám verzi nasazené aplikace ze settings ``APP_VERSION`` a odkaz na její zdroj pro patičku.

   :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

   :return: Slovník s klíčem ``app_version`` (prázdný řetězec, když verze není známá) a ``app_version_url``
           (výsledek :func:`app_version_url`).

.. py:function:: logout_next_url(request)

   Vrátí do kontextu šablony aktuální cestu požadavku pro použití jako ``next`` parametr po odhlášení.

   :param request: HTTP požadavek, z jehož atributu ``path`` se čte aktuální URL.

   :return: Vrací slovník.

.. py:function:: auto_logout_client(request)

   Automatický výpočet a import kontextu potrebného pro správně zobrzazení automatického logoutu na všech stránkach.

   :param request: Parametr ``request`` se předává do volání ``str()``, ``seconds_until_session_end()``, pracuje se s atributy ``user``, ovlivňuje větvení podmínek.

   :return: Vrací hodnotu podle větve zpracování, typicky: slovník, proměnná ``ctx``.

.. py:function:: main_shows(request)

   Připraví do kontextu šablony příznaky viditelnosti hlavních sekcí aplikace podle role přihlášeného uživatele.

   :param request: HTTP požadavek, z jehož atributu ``user`` se čte přihlášený uživatel a jeho role.

   :return: Vrací proměnná ``main_show``.
