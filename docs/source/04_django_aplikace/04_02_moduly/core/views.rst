CORE views
==========

Definice views.

.. py:currentmodule:: core.views

Třídy
------

.. py:class:: _SuffixNoLongerFreeError

   Zvolený suffix byl mezi načtením formuláře a uložením obsazen jiným požadavkem.


.. py:class:: DownloadFile

   Implementuje komponentu ``DownloadFile`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrátí požadovaný soubor nebo jeho náhled po ověření vazby k záznamu.

      Alternativní distribuce se vybírá GET parametrem ``distribution`` (např.
      ``?distribution=ocr/alto-xml``), nikoli samostatnou URL routou: požadavek tak zůstává na
      routě ``download_file`` a ``PermissionMiddleware`` na něj uplatní stejná oprávnění jako
      na běžné stažení souboru. Stáhnout lze jen distribuci z ``Soubor.available_distributions()``.
      Stejně se přes GET parametr ``paradata`` (např. ``?paradata=1&distribution=ocr/alto-xml``)
      stahují paradata zvolené distribuce; bez ``distribution`` jde o paradata původního souboru.

      Na routách náhledů (``thumb_small``/``thumb_large``) se vrací jen požadovaná miniatura; když chybí,
      končí požadavek chybou 404 a parametry ``distribution`` a ``paradata`` se ignorují. Routy náhledů chrání
      řádky oprávnění ``soubor_nahled_*``, které jsou u malého náhledu širší než ``soubor_stahnout_*``, takže
      přes ně nesmí vést cesta k originálu, distribuci ani paradatům.

      :param request: Parametr ``request`` předává se do volání ``add_message()``, ``url_has_allowed_host_and_scheme()``, pracuje se s atributy ``GET`` (včetně ``distribution`` a ``paradata``), ovlivňuje větvení podmínek.
      :param typ_vazby: Typ vazby souboru na doménový záznam.
      :param ident_cely: Identifikátor záznamu, ke kterému soubor patří.
      :param pk: Primární klíč souboru.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.
      :return: Odpověď s obsahem souboru, náhledem nebo redirect při chybě vazby.

      :raises Http404: Vyvolá se v konkrétních chybových větvích této funkce.


.. py:class:: DownloadThumbnailDZ

   Třída pohledu pro nahrání miniatury do DropZone při obnovení stránky.

   **Metody:**

   .. py:method:: get()

      Vrátí miniaturu souboru z dočasného uploadu po kontrole oprávnění a vazby.

      :param request: Parametr ``request`` předává se do volání ``SessionIdentifier()``, pracuje se s atributy ``session``, ovlivňuje větvení podmínek.
      :param typ_vazby: Typ vazby souboru na doménový záznam.
      :param ident_cely: Identifikátor záznamu, ke kterému soubor patří.
      :param pk: Primární klíč souboru.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.
      :return: Odpověď s miniaturou souboru.

      :raises PermissionDenied: Vyvolá se při splnění podmínky ``not request.session.get('session_uuid')``; nebo při splnění podmínky ``cache_ident is None or ident_cely != cache_ident or (not file_can_download)``.
      :raises Http404: Vyvolá se v konkrétních chybových větvích této funkce.


.. py:class:: DownloadThumbnailSmall

   Implementuje komponentu ``DownloadThumbnailSmall`` v rámci aplikace.


.. py:class:: DownloadThumbnailLarge

   Implementuje komponentu ``DownloadThumbnailLarge`` v rámci aplikace.


.. py:class:: UpdateFileView

   Třída pohledu pro zobrazení stránky pro nahrazení souboru.

   **Metody:**

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` předává se do volání ``error()``, ``get()``, pracuje se s atributy ``GET``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` se předává do volání ``get()``, vstupuje do návratové hodnoty.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``get()``, vstupuje do návratové hodnoty.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``redirect()``, výsledek volání ``get()``.

   .. py:method:: post()

      Po POST požadavku přesměruje uživatele na bezpečnou návratovou URL.

      :param request: Parametr ``request`` pracuje se s atributy ``GET``.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``post``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``post``.

      :return: Vrací výsledek volání ``redirect()``.

   .. py:method:: get_context_data()

      Vrací context data.

      :param kwargs: Parametr ``kwargs`` se předává do volání ``get_context_data()``.

      :return: Vrací proměnná ``context``.

   .. py:method:: dispatch()

      Inicializuje identifikaci session pro práci s cache nahraných souborů.

      :param request: Parametr ``request`` předává se do volání ``SessionIdentifier()``, ``dispatch()``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` se předává do volání ``dispatch()``, vstupuje do návratové hodnoty.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``dispatch()``, vstupuje do návratové hodnoty.
      :return: Výsledek standardního zpracování dispatch.


.. py:class:: UploadFileView

   Třída pohledu pro zobrazení stránky s uploadem souboru.

   **Metody:**

   .. py:method:: get_zaznam()

      Načte doménový záznam, ke kterému se budou soubory nahrávat.

      Dokument musí svým typem odpovídat ``typ_vazby`` (``model3d`` jen 3D model, ``dokument`` jen
      běžný dokument); neznámá hodnota ``typ_vazby`` se neinterpretuje jako projekt.

      :return: Vrací výsledek volání ``get_object_or_404()``.
      :raises Http404: Záznam neexistuje, typ dokumentu neodpovídá ``typ_vazby`` nebo je ``typ_vazby`` neznámá.

   .. py:method:: get_context_data()

      Vrací context data.

      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get_context_data``.

      :return: Vrací proměnná ``context``.

   .. py:method:: dispatch()

      Zpracuje HTTP požadavek na nahrání souboru s ověřením přístupu.

      :param request: HTTP požadavek.
      :param args: Poziční argumenty.
      :param kwargs: Pojmenované argumenty.
      :return: HTTP odpověď.

   .. py:method:: post()

      Po POST požadavku přesměruje uživatele na bezpečnou návratovou URL.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``post``.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``post``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``post``.

      :return: Vrací výsledek volání ``redirect()``.


.. py:class:: BasePostUploadView

   Abstraktní třída pro zpracování nahrávání souborů.

   Poskytuje společnou logiku pro upload nového souboru i nahrazení existujícího souboru.
   Implementuje kompletní workflow pro validaci nahrávaných souborů včetně kontroly MIME typů,
   antivirové kontroly a detekce šifrovaných souborů. Workflow zahrnuje: kontrolu přítomnosti
   souboru, validaci MIME typu a detekci šifrování, antivirovou kontrolu a předání validovaného
   souboru potomkům přes handle_upload(). Potomci musí tuto metodu implementovat.

   :ivar http_method_names: Povolené HTTP metody — pouze POST.
   :ivar source_url: Trasa uploadu odvozená z ``typ_vazby`` (``soubor/nahrat/<typ_vazby>/``); podle ní se volí
       whitelist MIME typů. Hodnotu zaslanou klientem server nepoužívá.
   :ivar fedora_transaction: Instance transakce pro práci s Fedora repository. Zakládá se až po úspěšné
       validaci souboru, těsně před voláním ``handle_upload()``.
   :ivar fedora_transaction_close_scheduled: ``True``, pokud ``handle_upload()`` předal transakci k uzavření
       po commitu databáze (viz ``_close_transaction_after_commit()``); jinak ji ``post()`` odvolá.
   :ivar original_filename: Původní název nahrávaného souboru.

   **Metody:**

   .. py:method:: post()

      Po POST požadavku přesměruje uživatele na bezpečnou návratovou URL.

      Metoda provádí kompletní validaci nahrávaného souboru před jeho uložením:
      - Kontroluje přítomnost souboru v requestu
      - Validuje MIME typ a detekuje šifrované soubory
      - Provádí antivirovou kontrolu obsahu
      - Až po úspěšné validaci založí Fedora transakci a deleguje finální zpracování na potomky
        prostřednictvím handle_upload()
      - Pokud handle_upload() transakci nepředá k uzavření (chybová odpověď) nebo vyvolá výjimku,
        provede rollback dosud aktivní transakce, aby ve Fedoře nezůstala viset otevřená

      Response Status Codes:
          200: Soubor byl úspěšně validován a zpracován
          400: Validační chyba (šifrovaný soubor, virus, selhání antivirové kontroly, neplatný MIME typ)
          413: Fotografie PAS má některou stranu delší než ``PAS_MAX_IMAGE_SIDE_PX``
          422: Fotografii PAS nelze bezpečně zbavit GPS (nezpracovatelný soubor)
          500: Chybějící soubor v requestu nebo neznámá chyba při zpracování

      :param request: Parametr ``request`` předává se do volání ``warning()``, ``handle_upload()``, pracuje se s atributem ``FILES``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` se předává do volání ``handle_upload()``, vstupuje do návratové hodnoty.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``handle_upload()``, vstupuje do návratové hodnoty.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``_unknown_error_response()``, výsledek volání ``JsonResponse()``, výsledek volání ``handle_upload()``.

   .. py:method:: _close_transaction_after_commit()

      Předá Fedora transakci k uzavření po commitu databáze.

      Nastaví na ``soubor_instance`` příznak, podle kterého signál po následném ``save()`` naplánuje
      commit transakce, a zaznamená, že ``post()`` už transakci nemá odvolávat.

      :param soubor_instance: Instance ``Soubor``, jejíž následné uložení uzavře aktivní transakci.

   .. py:method:: _rollback_unfinished_transaction()

      Odvolá Fedora transakci uploadu, pokud je stále aktivní.

      Chyba při rollbacku se jen zaloguje, aby nepřekryla původní odpověď nebo výjimku; neodvolaná
      transakce ve Fedoře později vyprší.

   .. py:method:: handle_upload()

      Abstraktní metoda pro implementaci konkrétního zpracování nahraného souboru.

      Tato metoda musí být implementována potomky třídy. Je volána z post() metody
      po úspěšné validaci souboru (MIME typ, antivirus). Potomci zde implementují
      specifickou logiku pro nové nahrání nebo aktualizaci existujícího souboru.

      Potomek pracuje s již založenou ``self.fedora_transaction``. Má-li se transakce commitnout, předá ji
      před posledním ``save()`` záznamu ``Soubor`` přes ``_close_transaction_after_commit()``; jinak ji
      ``post()`` po návratu odvolá, takže chybové větve rollback samy volat nemusí.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``handle_upload``.
      :param soubor: Nahraný soubor z requestu připravený k uložení.
      :param soubor_data: Binární obsah souboru v objektu ``BytesIO``.
      :param args: Dodatečné poziční argumenty z URL dispatcheru.
      :param kwargs: Dodatečné klíčové argumenty z URL (např. ``ident_cely``).
      :raises NotImplementedError: Pokud potomek metodu nepřepíše.

   .. py:method:: _append_duplicate_message()

      Přidá informaci o duplicitním souboru do odpovědi.

      Kontroluje, zda v systému již existuje soubor se stejným SHA-512 hashem.
      Pokud ano, přidá do response_data varovnou zprávu s informací o duplicitě
      včetně identifikátoru záznamu, ke kterému je duplicitní soubor připojen.
      :param response_data: Slovník s daty odpovědi, který se případně rozšíří o varování.
      :param duplikat: QuerySet duplicitních souborů podle hashe.
      :return: Upravený slovník odpovědi (beze změny, pokud duplicita není nalezena).

   .. py:method:: _append_rename_message()

      Přidá informaci o přejmenování souboru do odpovědi.

      Pokud byl soubor během uploadu přejmenován (typicky kvůli úpravě přípony
      pro soulad s MIME typem), přidá do response_data informační zprávu.
      :param response_data: Slovník s daty odpovědi, který se případně doplní o zprávu.
      :param renamed: Parametr ``renamed`` ovlivňuje větvení podmínek.
      :param new_name: Nově přidělený název souboru.
      :return: Upravený slovník odpovědi (beze změny, pokud k přejmenování nedošlo).

   .. py:method:: _unknown_error_response()

      Vrátí JSON odpověď s chybovou zprávou a HTTP status 500 pro neočekávané chyby
      při zpracování souboru, které nejsou pokryty specifickými error handlery.
      :return: JSON odpověď s obecnou chybou a HTTP statusem 500.


.. py:class:: NewFileUploadView

   Pohled pro nahrání nového souboru k záznamu (projekt, dokument, samostatný nález).

   Zpracovává workflow vytvoření nového souboru: kontrolu oprávnění (vč. anonymního přístupu
   pro projekty), rozlišení typu záznamu, validaci a úpravu přípony podle MIME typu, odstranění
   GPS dat z obrázků, uložení do Fedora repository, vytvoření databázového záznamu s metadaty,
   detekci duplicit podle SHA-512 hashe a zaznamenání události do historie.

   :ivar ident_cely: Identifikátor záznamu, ke kterému má být soubor nahrán.
   :ivar typ_vazby: Typ vazby — ``"projekt"``, ``"dokument"``, ``"model3d"`` nebo ``"pas"``.

   **Metody:**

   .. py:method:: handle_upload()

      Implementuje nahrání nového souboru k záznamu.

      Provádí workflow vytvoření nového souboru včetně kontroly oprávnění,
      generování názvu, uložení do repository a založení databázového záznamu.
      Podporuje anonymní upload pro oznámení a automaticky zpracovává metadata obrázků.

      Response Status Codes:
          200: Soubor úspěšně nahrán
          400: Chyba při nahrávání (transakční konflikt, MIME typ, atd.)
          403: Nedostatečná oprávnění nebo překročen limit souborů
          413: Fotografie PAS má některou stranu delší než ``PAS_MAX_IMAGE_SIDE_PX``
          422: Fotografii PAS nelze bezpečně zbavit GPS (nezpracovatelný soubor)
          500: Neexistující záznam nebo jiná interní chyba

      :param request: HTTP request s informacemi o uživateli a session.
      :param soubor: Nahraný soubor z requestu.
      :param soubor_data: Binární obsah souboru.
      :param args: Dodatečné poziční argumenty z URL.
      :param kwargs: Klíčové argumenty včetně ``ident_cely`` a ``typ_vazby``.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``JsonResponse()``, proměnná ``resolved``.

   .. py:method:: _resolve_object_and_name()

      Rozliší typ záznamu, zkontroluje oprávnění a vygeneruje standardizovaný název souboru.

      Na základě ident_cely a typ_vazby načte odpovídající záznam z databáze,
      ověří konzistenci mezi typ_vazby a skutečným typem objektu, zkontroluje
      oprávnění uživatele k nahrání souboru a vygeneruje standardizovaný název
      souboru podle příslušných konvencí.
      :param request: HTTP request s kontextem aktuálního uživatele.
      :param ident_cely: Úplný identifikátor cílového záznamu.
      :param filename: Původní název nahrávaného souboru.
      :param typ_vazby: Typ vazby (``projekt``, ``dokument``, ``model3d`` nebo ``pas``).
      :return: Při úspěchu dvojice ``(objekt, new_name)``, jinak ``JsonResponse`` s chybou.


.. py:class:: UpdateExistingFileUploadView

   Pohled pro nahrazení existujícího souboru novou verzí.

   Rozdíly oproti NewFileUploadView:
   - Vždy vyžaduje přihlášení uživatele (LoginRequiredMixin)
   - Nepodporuje projekty (pouze dokument, model3d, pas)
   - Zachovává původní název souboru, aktualizuje pouze příponu
   - Aktualizuje existující záznam v Fedora repository místo vytváření nového
   - V historii zaznamenává jako novou verzi, ne nový soubor

   :param typ_vazby: Typ vazby - "dokument", "model3d", nebo "pas"
   :type typ_vazby: str
   :param ident_cely: Identifikátor záznamu, ke kterému soubor patří
   :type ident_cely: str
   :param file_id: Primary key existujícího Soubor objektu
   :type file_id: int

   **Metody:**

   .. py:method:: handle_upload()

      Implementuje aktualizaci existujícího souboru novou verzí.

      Nahrazuje obsah existujícího souboru, zachovává název (s případnou úpravou
      přípony), aktualizuje repository a zapisuje novou verzi do historie.

      Response Status Codes:
          200: Soubor úspěšně aktualizován
          400: Chyba vazby, transakční konflikt, MIME typ nebo neplatný typ_vazby
          403: Nedostatečná oprávnění k nahrazení souboru
          413: Fotografie PAS má některou stranu delší než ``PAS_MAX_IMAGE_SIDE_PX``
          422: Fotografii PAS nelze bezpečně zbavit GPS (nezpracovatelný soubor)
          500: Chybějící vazba nebo jiná interní chyba

      :param request: HTTP request s informacemi o přihlášeném uživateli.
      :param soubor: Nový nahraný soubor z requestu.
      :param soubor_data: Binární obsah nového souboru.
      :param args: Dodatečné poziční argumenty z URL.
      :param kwargs: Klíčové argumenty včetně ``typ_vazby``, ``ident_cely`` a ``file_id``.
      :raises Http404: Pokud soubor s daným ``file_id`` neexistuje.
      :raises ZaznamSouborNotmatching: Pokud soubor nepatří k uvedenému záznamu.

      :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``permission_check``, výsledek volání ``JsonResponse()``, výsledek volání ``_unknown_error_response()``.

   .. py:method:: _check_update_permissions()

      Zkontroluje platnost typu vazby a oprávnění uživatele k nahrazení souboru.

      Na základě typ_vazby ověří, zda je nahrazení souboru povoleno pro daný typ
      záznamu, a zkontroluje oprávnění uživatele pomocí check_permissions.
      :param request: HTTP request s informacemi o přihlášeném uživateli.
      :param typ_vazby: Typ vazby (``dokument``, ``model3d`` nebo ``pas``).
      :param ident_cely: Úplný identifikátor záznamu.
      :param file_id: Primární klíč nahrazovaného souboru.
      :return: ``True`` při úspěchu, jinak ``JsonResponse`` s chybovým popisem.


.. py:class:: ExportMixinDate

   Mixin pro získaní názvu exportovaného souboru.

   **Metody:**

   .. py:method:: get_export_filename()

      Sestaví název exportního souboru s časovým razítkem.

      :param export_format: Cílový formát exportu (např. ``csv``, ``xlsx``).
      :param export_name: Volitelný základ názvu; pokud není zadán, použije ``self.export_name``.

      :return: Vrací výsledek volání ``format()``.


.. py:class:: PermissionFilterMixin

   Implementuje komponentu ``PermissionFilterMixin`` v rámci aplikace.

   **Metody:**

   .. py:method:: check_filter_permission()

      Ověří filter permission.

      :param qs: Parametr ``qs`` předává se do volání ``filter_by_permission()``, pracuje se s atributy ``filter``, vstupuje do návratové hodnoty.
      :param action: Identifikátor akce, která se má provést.

      :return: Vrací proměnná ``qs``.

   .. py:method:: filter_by_permission()

      Filtruje by permission.

      :param qs: Parametr ``qs`` předává se do volání ``filter()``, ``add_ownership_lookup()``, pracuje se s atributy ``annotate``, ``none``, vstupuje do návratové hodnoty.
      :param permission: Parametr ``permission`` předává se do volání ``filter()``, ``add_status_lookup()``, pracuje se s atributy ``base``, ``status``, ovlivňuje větvení podmínek.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``none()``, proměnná ``qs``.

   .. py:method:: add_status_lookup()

      Provádí operaci add status lookup.

      :param permission: Parametr ``permission`` předává se do volání ``sub()``, pracuje se s atributy ``status``.

      :return: Vrací proměnná ``filterdoc``.

   .. py:method:: add_ownership_lookup()

      Provádí operaci add ownership lookup.

      :param ownership: Uživatel nebo osoba ``ownership``, v jejímž kontextu se operace provádí.
      :param qs: Parametr ``qs`` slouží jako vstup pro logiku funkce ``add_ownership_lookup``.

      :return: Vrací výsledek volání ``Q()``.

   .. py:method:: add_accessibility_lookup()

      Provádí operaci add accessibility lookup.

      :param permission: Parametr ``permission`` předává se do volání ``filter()``, ``add_ownership_lookup()``, pracuje se s atributy ``accessibility``, vstupuje do návratové hodnoty.
      :param qs: Parametr ``qs`` předává se do volání ``filter()``, ``add_ownership_lookup()``, pracuje se s atributy ``filter``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``filter()``.


.. py:class:: SearchListView

   Třída pohledu pro tabulky záznamů, která je použita jako základ pro jednotlivé pohledy.

   **Metody:**

   .. py:method:: create_export()

      Vytvoří export výsledků vyhledávání v požadovaném formátu.

      :param export_format: Parametr ``export_format`` předává se do volání ``debug()``, ovlivňuje větvení podmínek.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``HttpResponse()``, proměnná ``response``.

   .. py:method:: postprocess_export_dataframe()

      Hook pro post-processing exportního DataFrame před přejmenováním sloupců.

      Metoda je volána v ``create_export`` po sestavení DataFramu z Redis snapshotů
      a po aplikaci ``filtered_column_order``, ale před přejmenováním sloupců na verbose names.
      Sloupce jsou v tuto chvíli identifikovány strojovými názvy (shodné s názvy v tabulce).

      Výchozí implementace vrací DataFrame beze změny. Podtřídy mohou přepsat tuto metodu
      pro aplikaci oprávnění nebo jiné úpravy dat.

      :param df: DataFrame sestavený z Redis snapshotů se strojovými názvy sloupců.
      :return: Upravený (nebo nezměněný) DataFrame.

   .. py:method:: init_translations()

      Provádí operaci init translations.

   .. py:method:: _get_sort_params()

      Vrací sort params.

      Hodnoty ``sort`` pochází z URL, proto se duplicity zahodí a počet termínů se omezí na
      ``max_sort_params``; další hodnoty se ignorují. Tím je omezená i práce, kterou
      ``filter_valid_sort_params`` vynaloží na ověření řazení.

      :return: Seznam unikátních názvů polí pro řazení, nejvýše ``max_sort_params``.

   .. py:method:: filter_valid_sort_params()

      Odstraní z parametrů řazení pole, která querysetu nelze použít pro ``order_by()``.

      Parametr ``sort`` pochází z URL a uživatel (nebo bot) ho může libovolně změnit. Každá hodnota se
      ověří sestavením SQL dotazu s řazením (``as_sql()``, bez spuštění dotazu v databázi). Samotné
      ``order_by()`` odmítne jen neexistující pole modelu, kdežto neplatné pole přes vazbu
      (např. ``vazba__neexistuje``) selže až při kompilaci dotazu. Neplatná pole se zalogují jako
      varování a vynechají, takže se seznam zobrazí s ostatním (nebo výchozím) řazením místo HTTP 500.

      :param qs: Queryset, nad kterým se bude řadit.
      :param sort_params: Seznam názvů polí pro řazení (po případném přejmenování na pole modelu).
      :return: Seznam polí, která lze použít v ``order_by()``.

   .. py:method:: get_context_data()

      Vrací context data.

      :param kwargs: Parametr ``kwargs`` se předává do volání ``get_context_data()``.

      :return: Vrací proměnná ``context``.

   .. py:method:: _is_query_cacheable()

      Vrací, zda je bezpečné zapnout cacheops cache pro aktuální filtr.

      cacheops sestavuje invalidační schéma (DNF) jako kartézský součin hodnot napříč
      vícehodnotovými filtry, takže rozsáhlé kombinace vedou k milionům konjunkcí a
      k vyčerpání paměti (OOM) při výpočtu ``cacheops.tree.dnfs``. Motivací jsou hluboké
      M2M filtry (předměty a objekty komponent), kontrola ale platí pro libovolný
      vícehodnotový GET parametr.

      Jako míra slouží součin počtů hodnot vícehodnotových GET parametrů. Jde
      o konzervativní odhad řádové velikosti DNF na základě multiplicity GET parametrů,
      nikoli o přímé měření struktury querysetu. Předpokládá se, že filtry odesílají
      každou hodnotu jako samostatný výskyt parametru (``?pole=1&pole=2``), jak to dělá
      ``forms.SelectMultiple``. Filtr, který by více hodnot kódoval do jednoho parametru
      (například oddělené čárkou), by tato kontrola nezachytila.

      Do součinu se nezapočítávají parametry stránkování, řazení a CSRF token
      (``page``, ``sort``, ``per_page``, ``csrfmiddlewaretoken``).

      :return: ``True`` pokud součin nepřekročí ``cache_filter_value_product_limit``.

   .. py:method:: get_queryset()

      Vrací queryset výsledků vyhledávání podle zadaných filtrů.

      Cacheops cache se zapíná pouze pro filtry, které projdou kontrolou
      ``_is_query_cacheable``. U rozsáhlých kombinací hodnot dotaz proběhne bez cache.

      :return: Vrací proměnná ``qs``.

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` předává se do volání ``get()``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` se předává do volání ``get()``, vstupuje do návratové hodnoty.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``get()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``get()``.


.. py:class:: StahnoutDataHistorickaView

   Třída pohledu pro stažení historické verze souboru nebo metadat z Fedory

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get``.
      :param model_name: Název modelu používaný pro cílení operace.
      :param ident_cely: Parametr ``ident_cely`` se předává do volání ``get()``.
      :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.

      :return: Vrací proměnná ``response``.
      :raises Http404: Vyvolá se při splnění podmínky ``Model is None``; také když historická verze
              souboru neexistuje nebo Fedora neodpoví.


.. py:class:: CheckUserAuthentication

   Implementuje komponentu ``CheckUserAuthentication`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` předává se do volání ``JsonResponse()``, pracuje se s atributy ``user``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.

      :return: Vrací výsledek volání ``JsonResponse()``.


.. py:class:: ExportTempValueMixin

   Společný základ pohledů pracujících s dočasnými hodnotami exportu v Redis.

   Vyžaduje přihlášení (anonym je přesměrován na přihlášení) a povoluje jen klíče
   ``export_<e-mail>_<suffix>`` patřící přihlášenému uživateli, tj. stejný tvar jména,
   jaký vytváří ``SearchListView.create_export``.

   **Metody:**

   .. py:method:: get_temp_name()

      Vrací ``temp_name`` z GET parametrů, pokud patří přihlášenému uživateli.

      Shoda je přesná: za prefixem ``export_<e-mail>_`` musí následovat právě 20 alfanumerických znaků
      (suffix generovaný v ``search_list.html``), takže e-mail, který je jen delším prefixem cizího e-mailu,
      nemůže získat přístup ke klíčům jiného uživatele.

      :return: Jméno dočasné hodnoty, nebo ``None`` pokud neodpovídá ``export_<e-mail>_<suffix>``.

   .. py:method:: forbidden_response()

      Vrací JSON odpověď se stavem 403 pro cizí nebo neplatné jméno dočasné hodnoty.

      :return: ``JsonResponse`` se stavem 403.


.. py:class:: ReadTempValueView

   Implementuje komponentu ``ReadTempValueView`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` pracuje se s atributy ``GET``.

      :return: Vrací výsledek volání ``JsonResponse()``.


.. py:class:: DeleteTempValueView

   Implementuje komponentu ``DeleteTempValueView`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` pracuje se s atributy ``GET``.

      :return: Vrací výsledek volání ``JsonResponse()``.


.. py:class:: AbortDownloadUpdateTempValueView

   Implementuje komponentu ``AbortDownloadUpdateTempValueView`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` pracuje se s atributy ``GET``.

      :return: Vrací výsledek volání ``JsonResponse()``.


.. py:class:: RosettaFileLevelMixinWithBackup

   Třída podledu pro práci s prekladmi doplnena o backup osubory.

   **Metody:**

   .. py:method:: po_file_path()

      Podle URL parametrů `kwargs` odvodí a vrátí cestu k `.po` souboru,

      který se má zobrazit nebo upravit.

      Pokud soubor neexistuje, vyvolá chybu 404.

      :return: Vrací proměnná ``path``.
      :raises Http404: Vyvolá se při zpracování zachycené výjimky typu ``IndexError``.

   .. py:method:: runtime_po_file_path()

      Ověří, zda je vybraný katalog zapisovatelný runtime ``django.po`` pro zvolený jazyk.

      Cesta musí odpovídat umístění překladů v ``LOCALE_PATHS`` i po rozlišení symbolických odkazů.

      :return: Kanonická cesta k cíli importu, nebo ``None`` pro ostatní katalogy.

   .. py:method:: _catalog_target_token()

      Označí katalog pro ověření cíle při odeslání formuláře.

      :param path: Cesta ke katalogu vybranému v aktuálním požadavku.
      :return: Token svázaný s cestou ke katalogu a typem pohledu.


.. py:class:: TranslationImportView

   Třída pohledu pro import překladových souborů.

   Mixin Rosetty musí být první, aby se uplatnily jeho dekorátory na ``dispatch``
   (``user_passes_test`` a ``never_cache``).

   **Metody:**

   .. py:method:: import_po_file_path()

      Ověří oprávnění překládat zvolený jazyk a dostupnost cíle importu.

      :return: Kanonická cesta k zapisovatelnému runtime katalogu ``django.po``.
      :raises Http404: Pokud uživatel jazyk nesmí překládat nebo vybraný katalog nepřijímá import.

   .. py:method:: get_initial()

      Sváže formulář s katalogem, na který právě ukazuje index v URL.

      :return: Výchozí hodnoty formuláře s identifikátorem vypočteným z kanonické cesty.
      :raises Http404: Pokud vybraný katalog nepřijímá import.

   .. py:method:: form_valid()

      Importuje nahraný katalog ``.po`` do runtime katalogu zvoleného jazyka.

      Formulář při vytváření ověří cíl a při validaci jeho identifikátor. Potom pohled předá
      nahraný soubor funkci ``import_translation_catalog`` (záloha, atomická náhrada ``.po``
      a ``.mo``). Výsledek oznámí přeloženou hláškou a podrobnosti případné chyby zapíše do logu.

      :param form: Validní ``TranslationImportForm``; nahraný soubor je v ``cleaned_data["file"]``.
      :return: Přesměrování na seznam katalogů (``rosetta-file-list``).
      :raises Http404: Pokud vybraný katalog nepřijímá import.

   .. py:method:: get_context_data()

      Vrací kontext formuláře importu pro zvolený jazyk a katalog.

      Cílový katalog se ověří při vytváření formuláře.

      :param kwargs: Parametr ``kwargs`` se předává do volání ``get_context_data()``.
      :return: Kontext s filtrem katalogů, jazykem, indexem a názvem aplikace katalogu.
      :raises Http404: Pokud vybraný katalog nepřijímá import.


.. py:class:: TranslationFileListWithBackupView

   Třída pohledu pro zobrazení prekladových souboru s backup souborami.

   **Metody:**

   .. py:method:: get_context_data()

      Vrací context data.

      :param kwargs: Parametr ``kwargs`` se předává do volání ``get_context_data()``.

      :return: Vrací proměnná ``context``.


.. py:class:: TranslationFormWithBackupView

   Pohled pro překlady a prohlížení záložních katalogů.

   **Metody:**

   .. py:method:: _publish_saved_catalog()

      Oznámí dokončený zápis, pokud nelze potvrdit shodu překladů a revize před uložením a po něm.

      :param request: Požadavek, který Rosetta předala se signálem ``post_save``.
      :param kwargs: Další argumenty signálu Rosetty.

   .. py:method:: post()

      Zaznamená revizi a překlady před úpravou katalogu a po potvrzení Rosetty posoudí jejich změnu.

      :param request: Požadavek s úpravami překladu.
      :param args: Poziční argumenty předané pohledu Rosetty.
      :param kwargs: Pojmenované argumenty předané pohledu Rosetty.
      :return: Odpověď Rosetty nebo přesměrování na seznam katalogů při změně cíle.
      :raises Http404: Pokud vybraný katalog je záloha.

   .. py:method:: get_context_data()

      Vrací context data.

      :param kwargs: Parametr ``kwargs`` se předává do volání ``get_context_data()``.

      :return: Vrací proměnná ``context``.


.. py:class:: TranslationFileDownloadBackup

   Třída pohledu pro stahování prekladových souboru is backup souborami.

   **Metody:**

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get``.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.

      :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``response``, výsledek volání ``HttpResponseRedirect()``.


.. py:class:: TranslationFileSmazatBackup

   Třída pohledu pro smazání backup prekladových souboru.

   **Metody:**

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``get``.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.

      :return: Vrací výsledek volání ``render_to_response()``.

   .. py:method:: post()

      Po POST požadavku přesměruje uživatele na bezpečnou návratovou URL.

      :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``post``.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``post``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``post``.

      :return: Vrací výsledek volání ``JsonResponse()``.


.. py:class:: PrometheusMetricsView

   Třída pohledu pro zobrazení prometheus metrik doplněna o mixin pro filtrování IP adres.

   **Metody:**

   .. py:method:: get()

      Zobrazí formulář nahrazení souboru po kontrole vazby souboru k záznamu.

      :param request: Parametr ``request`` předává se do volání ``ExportToDjangoView()``, vstupuje do návratové hodnoty.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``get``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``get``.

      :return: Vrací výsledek volání ``ExportToDjangoView()``.


.. py:class:: ApplicationRestartView

   Třída pohledu pro restartovani uwsgi aplikace.

   **Metody:**

   .. py:method:: post()

      Po POST požadavku přesměruje uživatele na bezpečnou návratovou URL.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, ``META``, ovlivňuje větvení podmínek.
      :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``post``.
      :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``post``.

      :return: Vrací výsledek volání ``redirect()``.
      :raises PermissionDenied: Vyvolá se při splnění podmínky ``request.user.hlavni_role.id != ROLE_ADMIN_ID``.


.. py:class:: DataImportProgress

   Implementuje komponentu ``DataImportProgress`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, ovlivňuje větvení podmínek.
      :param kwargs: Parametr ``kwargs`` pracuje se s atributy ``get``.

      :return: Vrací výsledek volání ``JsonResponse()``.
      :raises PermissionDenied: Vyvolá se při splnění podmínky ``not request.user.is_superuser``.


.. py:class:: DataImportStop

   Implementuje komponentu ``DataImportStop`` v rámci aplikace.

   **Metody:**

   .. py:method:: get()

      Vrací výsledek operace.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, ovlivňuje větvení podmínek.
      :param kwargs: Parametr ``kwargs`` pracuje se s atributy ``get``.

      :return: Vrací výsledek volání ``JsonResponse()``.
      :raises PermissionDenied: Vyvolá se při splnění podmínky ``not request.user.is_superuser``.


.. py:class:: DataImportProgressReportView

   Exportuje výsledky importu dat jako soubor Excel.

   **Metody:**

   .. py:method:: get()

      Sestaví a vrátí Excel report s výsledky validace a průběhu importu.

      :param request: HTTP požadavek, ověřuje se právo superuživatele.
      :param kwargs: Obsahuje ``job_id`` identifikující danou importní úlohu.
      :return: Soubor Excel (``application/vnd.openxmlformats-officedocument.spreadsheetml.sheet``) ke stažení.
      :raises PermissionDenied: Vyvolá se, pokud přihlášený uživatel není superuživatel.


.. py:class:: DataImportReportDownloadView

   Stáhne na disku archivovaný XLSX report importní úlohy podle jeho indexu.

   **Metody:**

   .. py:method:: get()

      Vrátí uložený XLSX report importní úlohy jako přílohu.

      Na rozdíl od ``DataImportProgressReportView`` (report sestavený za běhu z Redis, dostupný
      jen vlastníkovi úlohy) čte přímo soubor na disku podle JSON indexu — funguje i po expiraci
      Redis klíčů úlohy a je dostupný libovolnému superuživateli (index slouží k dohledání a
      obnově libovolného minulého importu, ne jen vlastního).

      :param request: HTTP požadavek, ověřuje se právo superuživatele.
      :param kwargs: Obsahuje ``job_id`` importní úlohy, jejíž report se stahuje.
      :return: ``FileResponse`` s obsahem XLSX souboru.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.
      :raises Http404: Pokud úloha není v indexu, nebo její soubor na disku chybí.


.. py:class:: DataImportStart

   Implementuje komponentu ``DataImportStart`` v rámci aplikace.

   **Metody:**

   .. py:method:: post()

      Spustí Celery task pro import dat.

      :param request: Parametr ``request`` předává se do volání ``delay()``, pracuje se s atributy ``user``, ovlivňuje větvení podmínek.
      :param kwargs: Parametr ``kwargs`` pracuje se s atributy ``get``.

      :return: Vrací výsledek volání ``JsonResponse()``.
      :raises PermissionDenied: Vyvolá se při splnění podmínky ``not request.user.is_superuser``.


.. py:class:: DataImportCancel

   Explicitní uvolnění importního locku — uživatelova akce „zruš a uvolni slot“.

   **Metody:**

   .. py:method:: post()

      Zruší importní úlohu a uvolní globální lock.

      Pro fázi ``awaiting_approval`` přímo uvolní lock (release), nastaví fázi ``canceled`` a
      expiruje per-job datové klíče na 6 h (report zůstane stažitelný). Force-cancel zaseklé
      ``awaiting_approval`` úlohy smí provést libovolný superuživatel. Pro fázi ``validating``
      je cancel ekvivalentní stop (nastaví stop sentinel; task uvolní lock ve svém ``finally``) —
      obranný no-op, z UI nedostupný. Pro ``importing`` a terminální fáze cancel odmítne.

      :param request: HTTP požadavek přihlášeného superuživatele.
      :param kwargs: Obsahuje ``job_id`` identifikující importní úlohu.
      :return: ``JsonResponse`` s výsledkem operace.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.


.. py:class:: DataImportReset

   Ruční reset zaseklé importní úlohy superuživatelem — jediná povolená obnova držení locku.

   Použije se, když worker validační/importní úlohy zemře (OOM/SIGKILL) a lock zůstane držený
   (až 48 h). Žádný automatický reaper neexistuje; uvolnění je výhradně tato vědomá akce admina.

   **Metody:**

   .. py:method:: post()

      Vynuceně resetuje zaseklou importní úlohu a uvolní globální lock.

      ``job_id`` se bere z URL (vlastní stránka běžící úlohy), jinak se dohledá ze zpětného
      odkazu ``IMPORT_DATA_ACTIVE_JOB_KEY`` (stránka „import běží — jiný admin“). Reset je
      povolen pro libovolnou ne-terminální fázi (``validating``/``importing``/``awaiting_approval``)
      a smí ho provést kterýkoli superuživatel — dead-worker úlohu typicky nemůže uvolnit
      její vlastník. Vlastní úklid a token-checked uvolnění locku provádí ``tasks.reset_import_job``.
      Aktivní validaci/import odmítne, pokud worker provedl checkpoint v posledních pěti minutách.
      Ani starší checkpoint nenahrazuje ruční ověření, že worker skutečně skončil.

      :param request: HTTP požadavek přihlášeného superuživatele.
      :param kwargs: Volitelně ``job_id`` identifikující importní úlohu.
      :return: ``JsonResponse`` s výsledkem operace.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.


Funkce
------

.. py:function:: index(request)

   Zobrazí hlavní stránku aplikace po přihlášení uživatele.

   :param request: HTTP požadavek aktuálního uživatele.

   :return: Vrací výsledek volání ``render()``.

.. py:function:: delete_file_DZ(request, typ_vazby, ident_cely, pk)

   Smaže soubor nahraný přes dropzone včetně záznamu v databázi i ve Fedora úložišti.

   :param request: HTTP požadavek obsahující session identifikátor dropzone uploadu.
   :param typ_vazby: Typ vazby souboru na doménový objekt (např. dokument, projekt, PAS).
   :param ident_cely: Identifikátor záznamu, ke kterému je soubor navázán.
   :param pk: Primární klíč mazaného souboru.

   :return: Vrací výsledek volání ``JsonResponse()``.

.. py:function:: delete_file(request, typ_vazby, ident_cely, pk)

   Smaže existující soubor, jeho databázový záznam i binární obsah v repozitáři.

   :param request: HTTP požadavek s metodou GET/POST a případnou návratovou URL.
   :param typ_vazby: Typ vazby souboru na navázaný doménový objekt.
   :param ident_cely: Identifikátor záznamu, u kterého se soubor odstraňuje.
   :param pk: Primární klíč mazaného souboru.

   :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``redirect()``, výsledek volání ``JsonResponse()``, výsledek volání ``render()``.

.. py:function:: _rename_file_safe_redirect(request)

   Vrátí bezpečnou návratovou URL z parametru ``next`` požadavku na přejmenování.

   :param request: HTTP požadavek s parametrem ``next`` v GET nebo POST.
   :return: Bezpečná návratová URL nebo domovská stránka.

.. py:function:: _rename_file_messages_response(request, message, status)

   Vrátí ``JsonResponse`` s frontovanými django zprávami pro AJAX modal (vzor ``delete_file``).

   :param request: HTTP požadavek, do jehož zpráv se přidá chybová hláška.
   :param message: Chybová zpráva k zobrazení uživateli.
   :param status: HTTP status odpovědi.
   :return: ``JsonResponse`` se seznamem zpráv v klíči ``messages``.

.. py:function:: rename_file(request, typ_vazby, ident_cely, pk)

   Přejmenuje existující soubor změnou suffixu na volnou povolenou hodnotu.

   Mění název v databázi (``soubor.nazev``), ve Fedoře (``ebucore:filename`` souboru i jeho potomků)
   a vyvolá přegenerování XML metadat navázaného záznamu. Dostupné pro dokumenty (včetně 3D modelů)
   a samostatné nálezy, které mají suffixové schéma názvů.

   :param request: HTTP požadavek s metodou GET (modal) nebo POST (provedení).
   :param typ_vazby: Typ vazby souboru na navázaný doménový objekt.
   :param ident_cely: Identifikátor záznamu, u kterého se soubor přejmenovává.
   :param pk: Primární klíč přejmenovávaného souboru.
   :return: Vrací modal (GET) nebo ``JsonResponse`` s přesměrováním či chybou (POST).

.. py:function:: get_projekt_soubor_name(projekt, file_name)

   Vygeneruje bezpečný název souboru pro upload do projektu.

   :param projekt: Projekt, ke kterému se soubor nahrává.
   :param file_name: Původní název nahrávaného souboru.

   :return: Vrací hodnotu podle větve zpracování, typicky: bool, hodnotu podle větve zpracování.

.. py:function:: check_stav_changed(request, zaznam, prefix)

   Ověří, zda se stav záznamu mezitím změnil oproti hodnotě odeslané ve formuláři.

   :param request: Parametr ``request`` předává se do volání ``CheckStavNotChangedForm()``, ``add_message()``, pracuje se s atributy ``method``, ``POST``, ovlivňuje větvení podmínek.
   :param zaznam: Ukládaný záznam, jehož stav se porovnává.
   :param prefix: Volitelný prefix formuláře použitý při renderování, nutný pro správné načtení ``old_stav`` z POST dat.

   :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

.. py:function:: redirect_ident_view(request, ident_cely)

   Přesměruje uživatele na detail záznamu nalezeného podle identifikátoru.
   Pokud identifikátor není nalezen mezi aktuálními, pokusí se hledat mezi dočasnými v historii.

   :param request: Parametr ``request`` předává se do volání ``redirect()``, ``get_absolute_url()``, vstupuje do návratové hodnoty.
   :param ident_cely: Hledaný identifikátor záznamu.

   :return: Vrací výsledek volání ``redirect()``.

.. py:function:: prolong_session(request)

   Vrátí zbývající čas relace pro AJAX prodloužení přihlášení.

   :param request: Parametr ``request`` předává se do volání ``seconds_until_idle_time_end()``.

   :return: Vrací výsledek volání ``JsonResponse()``.

.. py:function:: post_ajax_get_pas_and_pian_limit(request)

   Funkce pohledu pro získaní heatmapy.

   :param request: Parametr ``request`` se předává do volání ``loads()``, ``get_pas_from_envelope()``, pracuje se s atributy ``body``.

   :return: Vrací výsledek volání ``JsonResponse()``.

.. py:function:: normalize_pian_presnost(points)

   Přepočte id hesláře přesnosti PIANu na pořadové číslo 1–4, stejně jako to dělá
   :func:`core.utils.get_pian_from_envelope` pro mapy v detailu záznamu. Klient hodnotu ukazuje
   v popisku PIANu (``ident (přesnost)``).

   :param points: Seznam slovníků s klíčem ``presnost`` (id hesláře).

   :return: Vrací týž seznam s přepočtenou hodnotou ``presnost``.

.. py:function:: pian_geom_expression(geom_field)

   Vrací výraz pro geometrii PIANu posílanou do mapy jako WKT.

   PIAN s přesností „poloha podle katastru“ se v mapě zobrazuje jako **bod**, nikoli jako polygon
   katastrálního území (shodně s mapou v detailu akce). Posíláme proto rovnou reprezentativní bod
   (``ST_PointOnSurface``) – klient tak nemusí pravidlo znát a nepřenáší se zbytečně velký polygon.

   :param geom_field: Název geometrického pole na modelu Pian.

   :return: Vrací podmíněný výraz pro anotaci ``geom``.

.. py:function:: post_ajax_get_list_map_data(request, layer)

   Funkce pohledu pro datovou vrstvu mapy v záložce filtru výpisu.

   Vrací prvky daného workflow (``layer``) v aktuálním výřezu mapy ve stejném kontraktu jako
   :func:`post_ajax_get_pas_and_pian_limit` – tj. ``{"points"|"heat", "algorithm", "count"}`` –
   aby klient mohl znovupoužít stávající vykreslování. Dosáhne-li počet prvků ve výřezu hodnoty
   ``LIMIT_PRVKU_ZOBRAZENI_HEATMAP``, přepne se na heatmapu; **výjimkou je vrstva ``"3d"``
   (knihovna 3D), která heatmapu nemá a vždy vrací jednotlivé body** (stejně jako náhled 3D mapy).

   Detailní body respektují oprávnění příslušného výpisu, takže uživatel v mapě vidí jen záznamy,
   které smí vidět i v tabulce. Vrstva je orientační; vlastní filtrování tabulky zajišťuje
   serverový filtr ``geom_filter``.

   :param request: HTTP požadavek s tělem ``{"bounds": {...}, "zoom": int}``.
   :param layer: Identifikátor datové vrstvy (``"pas"`` | ``"projekt"`` | ``"akce"`` | ``"lokalita"`` | ``"3d"``).

   :return: Vrací výsledek volání ``JsonResponse()``.

.. py:function:: typ_vazby_odpovida_dokumentu(dokument, typ_vazby)

   Zjistí, zda ``typ_vazby`` odpovídá skutečnému typu dokumentu.

   Hodnoty ``model3d`` a ``dokument`` se k oprávněním i whitelistům MIME typů vážou odlišně, proto
   smí ``model3d`` patřit jen 3D modelu a ``dokument`` jen běžnému dokumentu.

   :param dokument: Dokument, ke kterému se soubor váže.
   :param typ_vazby: Typ vazby z URL (``model3d`` nebo ``dokument``).
   :return: ``True``, pokud typ vazby odpovídá typu dokumentu.

.. py:function:: check_soubor_vazba(typ_vazby, ident, id_zaznamu)

   Ověří soubor vazba.

   Hodnoty ``model3d`` a ``dokument`` se k oprávněním vážou odlišnými řádky matice, proto musí
   ``typ_vazby`` odpovídat skutečnému typu dokumentu (3D model vs. běžný dokument); jinak by šlo
   omezení přístupnosti obejít záměnou segmentu v URL.

   :param typ_vazby: Typ vazby z URL (``model3d``, ``dokument``, ``pas`` nebo ``projekt``).
   :param ident: Identifikátor ``ident`` používaný pro dohledání cílového záznamu.
   :param id_zaznamu: Primární klíč souboru, který musí patřit k záznamu.

   :return: ``True``, pokud soubor patří k záznamu odpovídajícího typu.
   :raises ZaznamSouborNotmatching: Soubor nepatří k záznamu nebo typ dokumentu neodpovídá ``typ_vazby``.
   :raises Http404: ``typ_vazby`` je neznámá hodnota (nebo záznam neexistuje); volající ji nezachytává,
       takže se vrací HTTP 404 místo chybové hlášky o vazbě.

.. py:function:: _check_import_ownership(request, job_id, redis_connector)

   Ověří, že přihlášený superuživatel je vlastníkem dané importní úlohy.

   :param request: HTTP požadavek s přihlášeným uživatelem.
   :param job_id: Identifikátor importní úlohy.
   :param redis_connector: Dekódující Redis spojení.
   :return: ``True`` pokud je uživatel vlastníkem úlohy; jinak ``False``.

.. py:function:: _cursor_param(request, name)

   Vrátí nezápornou celočíselnou hodnotu kurzoru z query parametrů.

   :param request: HTTP požadavek s query parametry průběžného načítání.
   :param name: Název parametru kurzoru.
   :return: Hodnota kurzoru; při chybějící, neplatné nebo záporné hodnotě vrací ``0``.

.. py:function:: _memoized_translator()

   Vrátí ``translate_status_value`` s pamětí výsledků v rámci jednoho požadavku.

   Historie a Fedora výsledky se v Redis přepisují jako celé slovníky (hodnota záznamu se může
   dodatečně změnit), takže je nelze krájet kurzorem jako append-only kanály. Počet *různých*
   hodnot je ale malý (``success``, chybová hláška, MIME typ …), zatímco počet položek roste s
   během — memoizace proto sníží počet skutečných překladů z O(n) na počet unikátních hodnot.

   Paměť žije pouze v rámci jednoho požadavku, takže se nemůže přenést locale jednoho admina
   do odpovědi jiného.

   :return: Funkce ``(raw) -> přeložená hodnota`` se sdílenou pamětí výsledků.

.. py:function:: _status_message_id(raw)

   Vrátí samotné ID stavové zprávy bez překladu/parametrů (pro porovnání v UI).

   UI potřebuje znát ID (např. ``cron.tasks.run_data_import.failed_lock_lost``) nezávisle na
   locale, aby mohl poradit re-upload — viz ``failedLockLostMessage`` větev v šabloně.

   :param raw: Hodnota z Redis (ID nebo obálka ``{id, params}``).
   :return: ID překladového řetězce, nebo ``None``.

.. py:function:: _expire_import_data_keys(redis_connector, job_id, ttl_seconds)

   Nastaví expiraci všem per-job datovým klíčům importní úlohy na ``ttl_seconds``.

   Klíče se pouze expirují, nikdy nemažou — report musí zůstat stažitelný po dobu retence.
   Seznam suffixů sdílí jediný zdroj pravdy s ``cron.tasks`` (``IMPORT_DATA_JOB_KEY_SUFFIXES``).

   :param redis_connector: Dekódující Redis spojení.
   :param job_id: Identifikátor importní úlohy.
   :param ttl_seconds: Doba retence v sekundách.
