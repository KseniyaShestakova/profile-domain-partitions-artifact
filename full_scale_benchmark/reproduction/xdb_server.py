"""Own a local XDB process for exactly the duration of an experiment."""
from contextlib import contextmanager
from pathlib import Path
import signal
import subprocess
import time
import psycopg2
from repro_paths import location, settings, resolve, configure
configure()


@contextmanager
def server(directory, port=None):
    port = settings()['postgres']['xdb_port'] if port is None else port
    here = Path(__file__).resolve().parent
    log_path = directory / 'xdb_server.log'
    with log_path.open('w') as log:
        child = subprocess.Popen([str(resolve(settings()['tools']['xdb_bin']) / 'postgres'),
            '-D', str(location('xdb_data')), '-k', settings()['postgres']['socket_dir'], '-p', str(port),
            '-h', settings()['postgres']['host']], stdout=log, stderr=log)
        try:
            dsn = 'dbname=postgres host=' + settings()['postgres']['socket_dir'] + ' port=' + str(port)
            for attempt in range(100):
                if child.poll() is not None:
                    raise RuntimeError(log_path.read_text())
                try:
                    connection = psycopg2.connect(dsn)
                    connection.close()
                    break
                except psycopg2.OperationalError:
                    time.sleep(.1)
            else:
                raise RuntimeError('XDB did not become ready')
            yield dsn
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                child.wait(timeout=30)
