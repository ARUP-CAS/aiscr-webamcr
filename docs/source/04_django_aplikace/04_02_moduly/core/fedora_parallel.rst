CORE fedora_parallel
====================

Modul fedora_parallel.

.. py:currentmodule:: core.fedora_parallel

Přehled modulu
--------------

Souběžné zpracování položek, které zapisují do Fedory, s omezeným počtem vláken.

Zápis jednoho záznamu do Fedory tráví většinu času čekáním na odpovědi (otevření transakce, kontrola
kontejneru, metadata, commit). Vlákna tato čekání překryjí. Hlavní vlákno úlohy přebírá výsledky
postupně, jak dobíhají, a samo zapisuje stav do Redisu a reportu; vlákna jen zpracují položku a vrátí
výsledek.

Třídy
------

.. py:class:: OutcomeStatus

   Stav zpracování jedné položky.


.. py:class:: Outcome

   Výsledek zpracování jedné položky.

   :param status: Stav zpracování.
   :param value: Návratová hodnota úlohy (jen u ``SUCCESS``).
   :param error: Výjimka, kterou úloha skončila (jen u ``FAILED``).
   :param traceback: Textový výpis zásobníku výjimky (jen u ``FAILED``).


.. py:class:: _WorkerConnections

   DB spojení vláken exekutoru jedné fáze.

   Vlákno používá své spojení pro všechny své položky, takže se nepřipojuje znovu pro každou položku.
   Po položce zavře jen spojení, které položka nechala nepoužitelné. Všechna spojení vláken se zavřou
   až po skončení fáze, z hlavního vlákna: ``ThreadPoolExecutor`` nemá hook na ukončení vlákna.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje prázdný seznam spojení.

   .. py:method:: after_task()

      Ve vlákně exekutoru zaznamená jeho spojení a zavře ta, která položka nechala nepoužitelná.

      Spojení se zavře, když zůstalo mimo režim autocommit (otevřená transakce), nebo když při něm
      nastala chyba databáze a neprojde kontrolou ``is_usable()``. Zdravé spojení zůstane otevřené pro
      další položku vlákna. Chyba při kontrole nebo zavření se zaloguje, aby nenahradila výsledek položky.

   .. py:method:: close_all()

      Po skončení vláken zavře z hlavního vlákna všechna zaznamenaná spojení.

      Django spojení jiného vlákna zavřít nedovolí, proto se na dobu zavření povolí sdílení mezi
      vlákny. Chyba při zavření jednoho spojení se zaloguje a nezastaví zavření ostatních.


Funkce
------

.. py:function:: _run_task(task, item, worker_connections)

   Zpracuje jednu položku a převede výsledek nebo výjimku na ``Outcome``.

   :param task: Funkce zpracovávající jednu položku.
   :param item: Zpracovávaná položka.
   :param worker_connections: Ve vlákně exekutoru spojení fáze: po úloze se zaznamenají a zavřou jen
       nepoužitelná, zbytek až po fázi. V hlavním vlákně ``None``, spojení se nezavírají.
   :return: ``SUCCESS`` s návratovou hodnotou úlohy, nebo ``FAILED`` s výjimkou a výpisem zásobníku.

.. py:function:: run_parallel(items, task, *, workers, should_stop, abort_event, on_abandoned)

   Zpracuje položky souběžně v nejvýš ``workers`` vláknech a vrací výsledky, jak dobíhají.

   Když ``should_stop`` vrátí ``True``, žádná další položka se už nespustí: úlohy čekající ve frontě
   exekutoru se zruší a vrátí jako ``UNATTEMPTED``, rozběhnuté úlohy doběhnou a jejich výsledky se
   vrátí, neodeslané položky se nakonec vrátí také jako ``UNATTEMPTED``. Neúspěch
   položky sám nic nezastaví; zda se po chybě pokračuje, rozhoduje volající přes ``should_stop``.
   ``should_stop`` se volá v hlavním vlákně před první položkou, po převzetí výsledků a pak nejméně
   jednou za ``_WAIT_TIMEOUT`` sekund, a to i po zastavení, dokud rozběhnuté úlohy dobíhají – volající
   tak může dál obnovovat svůj zámek. Po prvním ``True`` už jeho návratová hodnota nic nemění.

   Když fáze skončí předčasně – volající přestane číst výsledky (výjimka v těle jeho smyčky, ``break``)
   nebo výjimku vyvolá ``should_stop`` –, úlohy čekající ve frontě se zruší bez spuštění a nastaví se
   ``abort_event``, aby rozběhnuté úlohy mohly skončit dřív. Rozběhnuté úlohy přesto doběhnou a mohou
   zapsat data; jejich výsledky, které už volající nepřevezme přes iterátor, předá ``run_parallel`` po
   doběhnutí exekutoru funkci ``on_abandoned``.

   Úlohy běží v kopii kontextu volajícího (``contextvars``), aby se ve vláknech uplatnily
   kontextové proměnné, např. odložení aktualizace DigiArchivu během importu.

   Při ``workers <= 1`` se položky zpracují postupně v hlavním vlákně, se stejným pořadím kontrol
   jako dřívější sériová smyčka.

   :param items: Položky ke zpracování.
   :param task: Funkce zpracovávající jednu položku; její výjimka znamená neúspěch položky.
   :param workers: Nejvyšší počet souběžně zpracovávaných položek.
   :param should_stop: Funkce vracející ``True``, když se už nemají spouštět další položky.
   :param abort_event: Událost nastavená při předčasném ukončení fáze; úloha zpracovávající více kroků
       ji může ověřovat mezi kroky. Při ``workers <= 1`` se nenastavuje, protože úloha běží v hlavním
       vlákně a mezi položkami nic rozběhnutého nezůstává.
   :param on_abandoned: Funkce ``(index položky, položka, Outcome)`` volaná po předčasném ukončení fáze
       pro každou úlohu, která doběhla, ale její výsledek už iterátor nevrátil; volající jí výsledek
       zaznamená stejně jako v těle smyčky. Její výjimka se zaloguje a nepřekryje původní výjimku.
       Aby proběhla dřív než kód volajícího za smyčkou, má volající iterátor uzavřít
       (``contextlib.closing``).
   :return: Iterátor trojic ``(index položky, položka, Outcome)``, každá položka právě jednou.

.. py:function:: _report_abandoned(items, running, on_abandoned)

   Předá volajícímu výsledky úloh, které doběhly po předčasném ukončení fáze.

   Zrušené úlohy se nespustily a výsledek nemají. Výjimka ``on_abandoned`` se zaloguje a další výsledky
   se předají dál, protože fáze už končí jinou výjimkou, kterou nesmí překrýt.

   :param items: Položky fáze.
   :param running: Úlohy, jejichž výsledky iterátor nevrátil, ``future -> index položky``.
   :param on_abandoned: Funkce ``(index položky, položka, Outcome)`` zaznamenávající výsledek.

.. py:function:: _run_inline(items, task, should_stop)

   Zpracuje položky postupně v hlavním vlákně.

   :param items: Položky ke zpracování.
   :param task: Funkce zpracovávající jednu položku.
   :param should_stop: Funkce vracející ``True``, když se už nemají spouštět další položky.
   :return: Iterátor trojic ``(index položky, položka, Outcome)``.
