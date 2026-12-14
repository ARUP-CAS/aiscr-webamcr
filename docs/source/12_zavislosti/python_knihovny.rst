Použité knihovny a licence
==========================

Knihovny jsou do aplikace instalovány s využitím systému `pip` a jako statické soubory s využitím tagu `<script>`.

Níže je přehled licencí, které knihovny v aplikaci používají.

**MIT Licence** je velmi liberální licence, která umožňuje širokou škálu použití. Umožňuje uživatelům používat, kopírovat,
upravovat, spojovat, publikovat, distribuovat, sublicencovat a/nebo prodávat kopie softwaru a dovoluje uživatelům
držet u sebe zdrojový kód, pokud v souborech softwaru zachovají původní oznámení o autorských právech a licenci.

**GNU General Public License (GPL)** je *copyleft licence*, která vyžaduje, aby modifikované verze open source
software byly distribuovány pod stejnou licencí. To znamená, že každý software, který je odvozen od kódu pod GPL,
musí být také uvolněn pod GPL, pokud je distribuován. GPL zajišťuje, že software a jeho odvozené práce zůstanou
volně dostupné a chrání autorská práva autorů.

**BSD Licence** je sada *permissive* licencí, které jsou méně restriktivní než GPL. Povolují distribuci zdrojového
i binárního kódu s málo omezeními, což znamená, že software může být použit, modifikován a distribuován pro soukromé
i komerční účely. BSD licence obvykle vyžadují pouze zachování oznámení o autorských právech a seznamů podmínek
v redistribuovaných kódech.

**Apache Software License** je *permissive* licence podobná MIT a BSD licencím, ale obsahuje klauzuli o ochraně
proti zneužití jména. To znamená, že uživatelé mohou kopírovat, modifikovat a distribuovat software,
ale nesmí používat jméno projektu nebo jeho přispěvatelů k propagaci odvozených produktů bez předchozího písemného
souhlasu. Licence také explicitně deklaruje, že software je poskytován "tak, jak je", což chrání vývojáře
před právními nároky.

**Mozilla Public License 2.0** je *copyleft* licence, která umožňuje kombinaci MPL kódu s ne-MPL kódem v jednom
projektu. Na rozdíl od GPL, MPL nevyžaduje, aby celý software byl distribuován pod MPL, pokud používá MPL kód.
To umožňuje větší flexibilitu při integraci do různých projektů. Licence chrání vývojáře a zajišťuje, že kód
zůstane otevřený a přístupný pro komunitu.

Knihovny instalované pomocí pip
-------------------------------

Tabulka obsahuje přehled knihoven použitých v projektu, které byly nainstalovány prostřednictvím systému `pip`,
a jejich příslušné licence. Každý řádek v souboru představuje jednu knihovnu a obsahuje následující informace:

1. **Název knihovny**: Toto pole obsahuje oficiální název knihovny nebo softwarového balíčku použitého v projektu.
2. **Verze**: Verze knihovny, která je v projektu použita. Verze je důležitá pro určení kompatibility a zabezpečení knihovny.
3. **Licence**: Typ licence, pod kterou je knihovna distribuována. Licence může určovat, jak může být knihovna použita, modifikována a distribuována. Některé běžné typy licencí zahrnují MIT, GPL, Apache License atd.
4. **Odkaz**: Odkaz na domovskou stránku knihovny

Tento soubor je důležitý pro porozumění právním aspektům použitých knihoven a pro zajištění, že projekt dodržuje licenční požadavky všech použitých závislostí. Je důležité pravidelně aktualizovat tento soubor, aby odrážel jakékoli změny v použitých knihovnách nebo jejich licencích.

.. list-table:: Knihovny instalované s využitím `pip`
   :widths: 25 25 25 25
   :header-rows: 1

   * - Název knihovny
     - Verze
     - Licence
     - Odkaz
   * - Django
     - 6.0.11
     - BSD-3-Clause
     - https://www.djangoproject.com/
   * - Jinja2
     - 3.1.6
     - BSD License
     - https://github.com/pallets/jinja/
   * - MarkupSafe
     - 3.0.4
     - BSD-3-Clause
     - https://github.com/pallets/markupsafe/
   * - PyRTF3
     - 0.47.5
     - GNU General Public License (GPL); http://www.gnu.org/licenses/gpl.html
     - https://github.com/xoviat/pyrtf
   * - PySocks
     - 1.7.1
     - BSD
     - https://github.com/Anorov/PySocks
   * - PyYAML
     - 6.0.4
     - MIT; MIT License
     - https://pyyaml.org/
   * - Pygments
     - 2.21.0
     - BSD-2-Clause
     - https://pygments.org
   * - Sphinx
     - 9.2.0
     - BSD-2-Clause
     - https://www.sphinx-doc.org/
   * - Werkzeug
     - 3.1.9
     - BSD-3-Clause
     - https://github.com/pallets/werkzeug/
   * - alabaster
     - 1.0.0
     - BSD License
     - https://alabaster.readthedocs.io/
   * - amqp
     - 5.4.2
     - BSD; BSD License
     - http://github.com/celery/py-amqp
   * - anyio
     - 4.16.0
     - MIT
     - https://anyio.readthedocs.io/en/stable/versionhistory.html
   * - asgiref
     - 3.13.0
     - BSD-3-Clause
     - https://github.com/django/asgiref/
   * - attrs
     - 26.1.0
     - MIT
     - https://www.attrs.org/en/stable/changelog.html
   * - babel
     - 2.19.0
     - BSD-3-Clause
     - https://babel.pocoo.org/
   * - backports.zstd
     - 1.9.0
     - PSF-2.0
     - https://github.com/rogdham/backports.zstd
   * - beautifulsoup4
     - 4.15.0
     - MIT License
     - https://www.crummy.com/software/BeautifulSoup/bs4/
   * - billiard
     - 4.3.2
     - BSD; BSD License
     - https://github.com/celery/billiard
   * - bleach
     - 6.4.0
     - Apache Software License
     - https://github.com/mozilla/bleach
   * - brotli
     - 1.2.1
     - MIT
     - https://github.com/google/brotli
   * - build
     - 1.6.1
     - MIT
     - https://build.pypa.io
   * - celery
     - 5.6.3
     - BSD-3-Clause
     - https://docs.celeryq.dev/
   * - certifi
     - 2026.11.20
     - MPL-2.0; Mozilla Public License 2.0 (MPL 2.0)
     - https://github.com/certifi/python-certifi
   * - cffi
     - 2.1.1
     - MIT-0
     - https://cffi.readthedocs.io/en/latest/whatsnew.html
   * - cfgv
     - 3.5.0
     - MIT
     - https://github.com/asottile/cfgv
   * - charset-normalizer
     - 3.5.3
     - MIT
     - https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md
   * - click
     - 8.5.1
     - BSD-3-Clause
     - https://github.com/pallets/click/
   * - click-didyoumean
     - 0.3.1
     - MIT; MIT License
     - https://github.com/click-contrib/click-didyoumean
   * - click-plugins
     - 1.1.1.2
     - BSD License; New BSD
     - https://github.com/click-contrib/click-plugins
   * - click-repl
     - 0.4.1
     - MIT
     - https://github.com/click-contrib/click-repl
   * - confusable-homoglyphs
     - 3.3.1
     - MIT; MIT License
     - https://github.com/vhf/confusable_homoglyphs
   * - crispy-bootstrap5
     - 2026.9
     - MIT
     - https://github.com/django-crispy-forms/crispy-bootstrap5
   * - cron-descriptor
     - 1.4.5
     - MIT License
     - https://github.com/Salamek/cron-descriptor
   * - cryptography
     - 50.0.2
     - Apache-2.0 OR BSD-3-Clause
     - https://github.com/pyca/cryptography
   * - defusedxml
     - 0.7.1
     - PSFL; Python Software Foundation License
     - https://github.com/tiran/defusedxml
   * - distlib
     - 0.4.5
     - Python Software Foundation License; Python-2.0.1
     - https://github.com/pypa/distlib
   * - django-add-default-value
     - 0.10.0
     - Apache Software License; Apache-2.0
     - https://github.com/3YOURMIND/django-add-default-value
   * - django-appconf
     - 1.2.0
     - BSD; BSD License
     - https://django-appconf.readthedocs.io/
   * - django-auto-logout
     - 0.5.1
     - BSD; BSD License
     - https://github.com/bugov/django-auto-logout
   * - django-autocomplete-light
     - 5.0.0
     - MIT; MIT License
     - http://django-autocomplete-light.rtfd.org
   * - django-cacheops
     - 7.2
     - BSD; BSD License
     - http://github.com/Suor/django-cacheops
   * - django-celery-beat
     - 2.9.0
     - BSD; BSD License
     - https://github.com/celery/django-celery-beat
   * - django-crispy-forms
     - 2.7
     - MIT
     - https://github.com/django-crispy-forms/django-crispy-forms
   * - django-debug-toolbar
     - 8.0.0
     - BSD License; BSD-3-Clause
     - https://github.com/django-commons/django-debug-toolbar
   * - django-extensions
     - 4.1
     - MIT
     - https://github.com/django-extensions/django-extensions
   * - django-filter
     - 26.2
     - BSD License
     - https://github.com/carltongibson/django-filter/tree/main
   * - django-libsass
     - 0.9
     - BSD; BSD License
     - https://github.com/torchbox/django-libsass
   * - django-livereload-server
     - 0.5.1
     - BSD License
     - https://github.com/tjwalch/django-livereload-server
   * - django-model-utils
     - 5.0.0
     - BSD; BSD License
     - https://github.com/jazzband/django-model-utils
   * - django-object-actions
     - 5.1.2
     - Apache Software License; Apache-2.0
     - https://github.com/crccheck/django-object-actions
   * - django-prometheus
     - 2.5.0
     - Apache; Apache Software License
     - http://github.com/korfuri/django-prometheus
   * - django-recaptcha
     - 4.1.0
     - BSD; BSD License
     - https://github.com/django-recaptcha/django-recaptcha
   * - django-registration
     - 5.2.1
     - BSD License; BSD-3-Clause
     - https://django-registration.readthedocs.io/
   * - django-rosetta
     - 0.10.4
     - MIT; MIT License
     - https://github.com/mbi/django-rosetta
   * - django-tables2
     - 3.0.1
     - All changes made to django-tables2 since forking from django-tables
are Copyright (c) 2011, Bradley Ayers <http://bradleyayers.com>
All rights reserved.

Redistribution is permitted under the same terms as the original
django-tables license. The original django-tables license is included
below.


Copyright (c) 2008, Michael Elsdörfer <http://elsdoerfer.name>
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:

    1. Redistributions of source code must retain the above copyright
       notice, this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above
       copyright notice, this list of conditions and the following
       disclaimer in the documentation and/or other materials
       provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS
FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT,
INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING,
BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN
ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.; BSD License
     - https://github.com/jieter/django-tables2/
   * - django-tables2-column-shifter
     - 2.2.0
     - BSD; BSD License
     - https://github.com/djk2/django-tables2-column-shifter
   * - django-timezone-field
     - 7.2.2
     - BSD License; BSD-2-Clause
     - https://github.com/mfogel/django-timezone-field/
   * - django-widget-tweaks
     - 1.5.1
     - MIT License; MIT license
     - https://github.com/jazzband/django-widget-tweaks
   * - django_celery_results
     - 2.6.0
     - BSD; BSD License
     - https://github.com/celery/django-celery-results
   * - django_compressor
     - 4.7.0
     - MIT
     - https://django-compressor.readthedocs.io/en/latest/
   * - djangorestframework
     - 3.18.3
     - BSD-3-Clause
     - https://www.django-rest-framework.org
   * - docutils
     - 0.22.4
     - BSD License; GNU General Public License (GPL); Public Domain
     - https://docutils.sourceforge.io
   * - et_xmlfile
     - 2.0.0
     - MIT; MIT License
     - https://foss.heptapod.net/openpyxl/et_xmlfile
   * - filelock
     - 4.5.3
     - MIT
     - https://github.com/tox-dev/filelock
   * - freezegun
     - 1.5.5
     - Apache-2.0
     - https://github.com/spulec/freezegun
   * - funcy
     - 2.1
     - BSD; BSD License
     - https://github.com/Suor/funcy
   * - h11
     - 0.16.0
     - MIT; MIT License
     - https://github.com/python-hyper/h11
   * - httpcore
     - 1.0.9
     - BSD-3-Clause
     - https://www.encode.io/httpcore/
   * - httpx
     - 0.29.0
     - BSD-3-Clause
     - https://github.com/encode/httpx
   * - identify
     - 2.6.20
     - MIT
     - https://github.com/pre-commit/identify
   * - idna
     - 3.22
     - BSD-3-Clause
     - https://github.com/kjd/idna
   * - imagesize
     - 2.0.1
     - MIT
     - https://github.com/shibukawa/imagesize_py
   * - inflate64
     - 1.0.4
     - GNU Lesser General Public License v2 or later (LGPLv2+); LGPL-2.1-or-later
     - https://inflate64.readthedocs.io/
   * - kombu
     - 5.7.0
     - BSD-3-Clause
     - https://kombu.readthedocs.io
   * - libsass
     - 0.23.0
     - MIT; MIT License
     - https://sass.github.io/libsass-python/
   * - lxml
     - 6.2.1
     - BSD-3-Clause
     - https://lxml.de/
   * - multivolumefile
     - 0.2.3
     - GNU Lesser General Public License v2 or later (LGPLv2+); LGPL-2.1+
     - https://github.com/miurahr/multivolume
   * - nodeenv
     - 1.12.0
     - BSD; BSD License
     - https://github.com/ekalinin/nodeenv
   * - numpy
     - 2.5.5
     - BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0
     - https://numpy.org
   * - odfpy
     - 1.4.1
     - Apache Software License; GNU General Public License (GPL); GNU Library or Lesser General Public License (LGPL)
     - https://github.com/eea/odfpy
   * - openpyxl
     - 3.1.5
     - MIT; MIT License
     - https://openpyxl.readthedocs.io
   * - outcome
     - 1.3.0post0
     - Apache Software License; MIT License; MIT OR Apache-2.0
     - https://github.com/python-trio/outcome
   * - packaging
     - 26.4
     - Apache-2.0 OR BSD-2-Clause
     - https://github.com/pypa/packaging
   * - pandas
     - 3.1.2
     - BSD-3-Clause
     - https://pandas.pydata.org
   * - pdf2image
     - 1.17.1
     - MIT; MIT License
     - https://github.com/Belval/pdf2image
   * - phonenumbers
     - 9.0.45
     - Apache-2.0
     - https://github.com/daviddrysdale/python-phonenumbers
   * - piexif
     - 1.1.3
     - MIT; MIT License
     - https://github.com/hMatoba/Piexif
   * - pillow
     - 13.0.0
     - MIT-CMU
     - https://python-pillow.org
   * - pip
     - 26.3.1
     - MIT
     - https://pip.pypa.io/
   * - pip-licenses
     - 6.0.2
     - MIT
     - https://github.com/raimon49/pip-licenses
   * - pip-tools
     - 7.6.2
     - BSD-3-Clause
     - https://github.com/jazzband/pip-tools/
   * - platformdirs
     - 4.14.10
     - MIT
     - https://github.com/tox-dev/platformdirs
   * - polib
     - 1.2.0
     - MIT; MIT License
     - https://github.com/izimobil/polib/
   * - pre_commit
     - 4.7.0
     - MIT
     - https://github.com/pre-commit/pre-commit
   * - prettytable
     - 3.19.0
     - BSD-3-Clause
     - https://github.com/prettytable/prettytable
   * - prometheus_client
     - 0.26.0
     - Apache-2.0 AND BSD-2-Clause
     - https://github.com/prometheus/client_python
   * - prompt_toolkit
     - 3.0.53
     - BSD License
     - https://github.com/prompt-toolkit/python-prompt-toolkit
   * - psutil
     - 7.2.2
     - BSD-3-Clause
     - https://github.com/giampaolo/psutil
   * - psycopg2-binary
     - 2.9.13
     - GNU Library or Lesser General Public License (LGPL); LGPL with exceptions
     - https://psycopg.org/
   * - py7zr
     - 1.1.4
     - LGPL-2.1-or-later
     - https://py7zr.readthedocs.io/
   * - pyOpenSSL
     - 26.4.0
     - Apache License, Version 2.0; Apache Software License
     - https://pyopenssl.org/
   * - pybcj
     - 1.0.8
     - LGPL-2.1-or-later
     - https://pypi.org/project/pybcj
   * - pycparser
     - 3.12
     - BSD-3-Clause
     - https://github.com/eliben/pycparser
   * - pycryptodomex
     - 3.24.2
     - BSD License; BSD, Public Domain; Public Domain
     - https://www.pycryptodome.org
   * - pyparsing
     - 3.3.3
     - MIT
     - https://github.com/pyparsing/pyparsing/
   * - pypdf
     - 7.1.1
     - BSD-3-Clause
     - https://github.com/py-pdf/pypdf
   * - pyppmd
     - 1.3.3
     - LGPL-2.1-or-later
     - https://pyppmd.readthedocs.io/
   * - pyproject_hooks
     - 1.3.3
     - MIT
     - https://github.com/pypa/pyproject-hooks
   * - python-crontab
     - 3.4.0
     - LGPLv3
     - https://gitlab.com/doctormo/python-crontab/
   * - python-dateutil
     - 4.0.0
     - BSD-3-Clause
     - https://github.com/dateutil/dateutil
   * - python-discovery
     - 1.9.12
     - MIT
     - https://github.com/tox-dev/python-discovery
   * - python-logstash
     - 0.4.8
     - MIT; MIT License
     - https://github.com/vklochan/python-logstash
   * - python-magic
     - 0.4.27
     - MIT; MIT License
     - http://github.com/ahupp/python-magic
   * - pytz
     - 2026.6
     - MIT; MIT License
     - http://pythonhosted.org/pytz
   * - rarfile
     - 4.5
     - ISC; ISC License (ISCL)
     - https://github.com/markokr/rarfile
   * - rcssmin
     - 1.3.0
     - Apache-2.0
     - https://opensource.perlig.de/rcssmin/
   * - rdflib
     - 7.6.0
     - BSD License; BSD-3-Clause
     - https://github.com/RDFLib/rdflib
   * - redis
     - 8.1.0
     - MIT
     - https://github.com/redis/redis-py
   * - reportlab
     - 5.1.0
     - BSD License; BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc.
     - https://www.reportlab.com/
   * - requests
     - 2.34.2
     - Apache Software License; Apache-2.0
     - https://github.com/psf/requests
   * - rjsmin
     - 1.3.0
     - Apache-2.0
     - https://opensource.perlig.de/rjsmin/
   * - roman-numerals
     - 4.1.0
     - 0BSD OR CC0-1.0
     - https://github.com/AA-Turner/roman-numerals/blob/master/CHANGES.rst
   * - ruamel.yaml
     - 0.19.1
     - MIT; MIT License
     - https://sourceforge.net/p/ruamel-yaml/code/ci/default/tree/
   * - selenium
     - 4.53.0
     - Apache-2.0
     - https://www.selenium.dev
   * - setuptools
     - 84.2.1
     - MIT
     - https://github.com/pypa/setuptools
   * - simplejson
     - 4.3.0
     - MIT OR AFL-2.1
     - https://github.com/simplejson/simplejson
   * - sniffio
     - 1.3.1
     - Apache Software License; MIT License; MIT OR Apache-2.0
     - https://github.com/python-trio/sniffio
   * - snowballstemmer
     - 3.2.1
     - BSD-3-Clause
     - https://github.com/snowballstem/snowball
   * - sortedcontainers
     - 2.4.0
     - Apache 2.0; Apache Software License
     - http://www.grantjenks.com/docs/sortedcontainers/
   * - soupsieve
     - 4.1.5
     - MIT
     - https://github.com/facelessuser/soupsieve
   * - sphinx_rtd_theme
     - 3.1.0
     - MIT; MIT License
     - https://sphinx-rtd-theme.readthedocs.io/
   * - sphinxcontrib-applehelp
     - 2.0.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sphinxcontrib-devhelp
     - 2.0.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sphinxcontrib-googleanalytics
     - 0.6
     - BSD-3-Clause
     - https://github.com/sphinx-contrib/googleanalytics
   * - sphinxcontrib-htmlhelp
     - 2.1.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sphinxcontrib-jquery
     - 4.1
     - BSD License
     - https://github.com/sphinx-contrib/jquery/
   * - sphinxcontrib-jsmath
     - 2.0.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sphinxcontrib-mermaid
     - 2.1.1
     - BSD-2-Clause
     - https://github.com/mgaitan/sphinxcontrib-mermaid
   * - sphinxcontrib-qthelp
     - 2.0.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sphinxcontrib-serializinghtml
     - 2.0.0
     - BSD License
     - https://www.sphinx-doc.org/
   * - sqlparse
     - 0.6.1
     - BSD License
     - https://github.com/andialbrecht/sqlparse
   * - tablib
     - 3.10.0
     - MIT License
     - https://tablib.readthedocs.io
   * - tabulate
     - 0.10.0
     - MIT
     - https://github.com/astanin/python-tabulate
   * - texttable
     - 1.7.5
     - MIT
     - https://github.com/foutaise/texttable/
   * - tornado
     - 6.6.2
     - Apache Software License; Apache-2.0
     - http://www.tornadoweb.org/
   * - trio
     - 0.35.0
     - MIT OR Apache-2.0
     - https://github.com/python-trio/trio
   * - trio-websocket
     - 0.12.2
     - MIT License
     - https://github.com/python-trio/trio-websocket
   * - typing_extensions
     - 4.16.0
     - PSF-2.0
     - https://github.com/python/typing_extensions
   * - tzdata
     - 2026.6
     - Apache-2.0
     - https://github.com/python/tzdata
   * - tzlocal
     - 5.4.5
     - MIT
     - https://github.com/regebro/tzlocal/blob/master/CHANGES.txt
   * - uWSGI
     - 2.0.31
     - GNU General Public License v2 or later (GPLv2+); GPLv2+
     - https://uwsgi-docs.readthedocs.io/en/latest/
   * - urllib3
     - 2.8.0
     - MIT
     - https://github.com/urllib3/urllib3/blob/main/CHANGES.rst
   * - vine
     - 5.1.0
     - BSD; BSD License
     - https://github.com/celery/vine
   * - virtualenv
     - 21.17.5
     - MIT
     - https://github.com/pypa/virtualenv
   * - wcwidth
     - 0.9.6
     - MIT License
     - https://github.com/jquast/wcwidth
   * - webencodings
     - 0.6.1
     - BSD License
     - https://github.com/CourtBouillon/webencodings
   * - websocket-client
     - 1.9.2
     - Apache-2.0
     - https://github.com/websocket-client/websocket-client
   * - wheel
     - 0.48.0
     - MIT
     - https://github.com/pypa/wheel
   * - wsproto
     - 1.3.2
     - MIT
     - https://github.com/python-hyper/wsproto/
   * - xlrd
     - 2.0.2
     - BSD; BSD License
     - http://www.python-excel.org/
   * - xlwt
     - 1.3.0
     - BSD; BSD License
     - http://www.python-excel.org/


Ostatní knihovny a závislosti
-------------------------------

Použité JavaScript knihovny a Docker image jsou uvedeny v samostatné části dokumentace.

:doc:`Docker image </12_zavislosti/docker_images>`.
:doc:`JavaScript knihovny </12_zavislosti/javascript_knihovny>`.

