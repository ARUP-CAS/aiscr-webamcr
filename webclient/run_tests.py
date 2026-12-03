import argparse
import logging
import os
import re
import subprocess
import sys
from io import StringIO
from threading import Thread

import logstash

parser = argparse.ArgumentParser()
parser.add_argument("-f", "--fail", help="provede neúspěšné testy", action="store_true")
parser.add_argument("-a", "--all", help="provede všechny testy", action="store_true")
parser.add_argument("-t", "--test", type=int, help="provede test daného čísla")
parser.add_argument("-s", "--soubor", help="uloží výstup do souboru", action="store_true")
args = parser.parse_args()

SETTINGS = "webclient.settings.dev_test"

logger = logging.getLogger("webamcr.test_runner")
# logger.setLevel(logging.INFO)
logger.addHandler(logstash.TCPLogstashHandler(host="logstash", version=1, tags="dev_test"))
logger.info("amcr_test_runner.start")

if args.fail is True:
    import pandas

    from webclient.settings.dev_test import TEST_SCREENSHOT_PATH

    if os.path.isfile(f"{TEST_SCREENSHOT_PATH}results.xlsx"):
        data = pandas.read_excel(f"{TEST_SCREENSHOT_PATH}results.xlsx")
        d = data.values.tolist()
        test_list = []
        for line in d:
            if line[3] != "OK" and isinstance(line[3], float) is not True:
                test_list.append(line[2])
        if len(test_list) == 0:
            print("Všechny testy OK")
            exit()

    else:
        print("Nenalezn soubor s výsledky")
        exit()
elif args.test is not None:
    import pandas

    from webclient.settings.dev_test import TEST_SCREENSHOT_PATH

    if os.path.isfile(f"{TEST_SCREENSHOT_PATH}results.xlsx"):
        data = pandas.read_excel(f"{TEST_SCREENSHOT_PATH}results.xlsx")
        d = data.values.tolist()
        test_list = []
        for line in d:
            if line[0] == args.test:
                test_list.append(line[2])
                break
        if len(test_list) == 0:
            print(f"Test {args.test} nenalezen.")
            exit()
else:
    test_list = [
        "core.tests.test_selenium",
        "core.tests.test_selenium_distribuce",
        "projekt.tests.test_selenium",
        "dokument.tests.test_selenium",
        "lokalita.tests.test_selenium",
        "arch_z.tests.test_selenium",
        "pas.tests.test_selenium",
        "oznameni.tests.test_selenium",
        "ez.tests.test_selenium",
        "uzivatel.tests.test_selenium",
        "heslar.tests.test_selenium",
        "core.tests.test_fedora_integration_child_walk",
        "core.tests.test_fedora_integration_paradata",
        "core.tests.test_organization_ownership",
        "core.tests.test_mappers.test_organizace_mapper",
        "cron.tests.test_run_data_import_organizace",
        "heslar.tests.test_organization_import_guard",
    ]


output_buffer = StringIO()


def reader_and_capture(pipe):
    """
    Provádí operaci reader and capture.

    :param pipe: Stream (pipe), ze kterého se průběžně čte výstup podprocesu.
    """
    while True:
        line = pipe.readline()
        if not line:
            break
        print(line, end="")
        output_buffer.write(line)


def filelog(pipe):
    """
    Provádí operaci filelog.

    :param pipe: Stream (pipe), ze kterého se průběžně čte výstup podprocesu.
    """
    with open("/vol/web/selenium_test/test.log", "a") as file:
        while True:
            line = pipe.read(1)
            file.write(line)
            if not line:
                break


logger.info("amcr_test_runner.start_test")
# Migruje se vzorová DB přes alias default (v dev_test ukazuje na TEST_DATABASE_NAME stejně jako test_db).
# Datové migrace (RunPython) se bez .using() dotazují přes default; při migraci přes test_db by šly druhým
# spojením do téže DB a čekaly by na zámek ALTER TABLE z vlastní migrace až do statement_timeout.
subprocess.run(f"python3 manage.py migrate --settings={SETTINGS}", text=True, shell=True)

process = subprocess.Popen(
    f"python3 manage.py test {' '.join(test_list)} --settings={SETTINGS} --noinput --verbosity=2",
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    shell=True,
)
reader = filelog if args.soubor is True else reader_and_capture
readers = [Thread(target=reader, args=[pipe]) for pipe in (process.stdout, process.stderr)]
for thread in readers:
    thread.start()
process.wait()
# Řádky s výsledkem musí být načtené dříve, než se výstup vyhodnotí.
for thread in readers:
    thread.join()

logger.info("amcr_test_runner.end")

stdout_text = output_buffer.getvalue()

# Zápis do logu
with open("/vol/web/selenium_test/test_output.log", "w") as f:
    f.write(stdout_text)
# Parsování z výstupu
ran_match = re.search(r"Ran (\d+) tests?", stdout_text)
failures_match = re.search(r"failures=(\d+)", stdout_text)
errors_match = re.search(r"errors=(\d+)", stdout_text)
ok_match = re.search(r"\nOK\n", stdout_text)

# Bez řádku "Ran N tests" běh nepřinesl žádný výsledek. S volbou -s se výstup zapisuje jen do souboru,
# proto ho zde nelze posoudit.
if args.soubor is not True and process.returncode != 0 and ran_match is None:
    sys.exit(f"Testy nepřinesly žádný výsledek, manage.py test skončil kódem {process.returncode}.")

ran = int(ran_match.group(1)) if ran_match else 0
failures = int(failures_match.group(1)) if failures_match else 0
errors = int(errors_match.group(1)) if errors_match else 0
passed = ran - failures - errors if ran > 0 else 0

# Výstup do souboru pro GitHub Actions
with open("/vol/web/selenium_test/test_summary.env", "w") as f:
    f.write(f"PASSED={passed}\n")
    f.write(f"FAILED={failures + errors}\n")

# Neúspěšné testy hlásí souhrn, který vyhodnotí workflow Run tests, proto skript i pro ně končí nulovým kódem.
# Nenulový kód znamená běh bez výsledků a workflow se zastaví dříve, než by stáhlo starý souhrn.
