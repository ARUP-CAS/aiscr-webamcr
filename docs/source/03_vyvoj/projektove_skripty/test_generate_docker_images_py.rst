Skript test_generate_docker_images.py
=====================================

Automaticky generovaná dokumentace skriptu ``scripts/test_generate_docker_images.py``.

.. py:currentmodule:: scripts.test_generate_docker_images

Přehled modulu
--------------

Regrese čtení odkazů na container image, které generátor dokumentace vypisuje v přehledu image.

Třídy
------

.. py:class:: DockerImageReferenceTests

   Ověří, že připnutý digest nezmění název image ani zobrazenou verzi.

   **Metody:**

   .. py:method:: test_digest_is_ignored_for_name_and_version()

      Odkaz s digestem i bez něj dá stejný název a stejnou verzi.

   .. py:method:: test_pinned_compose_images_keep_their_metadata_key()

      Připnuté image v compose souboru se spárují se záznamem metadat podle názvu bez tagu.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_generate_docker_images.py
   :language: python
   :linenos:
