"""Own local estimator servers only when this campaign starts them."""
from contextlib import contextmanager
from pathlib import Path
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def server(method, log_path):
    if method == 'factorjoin_job_sampling':
        method = 'postgres'
    definitions = {
        'postgres': ('/opt/homebrew/opt/postgresql@16/bin/postgres',
                     'full_scale_benchmark/postgres-data', 55432),
        'price': ('full_scale_benchmark/reproduction/pilot_install/bin/postgres',
                  'full_scale_benchmark/reproduction/pilot_data', 55435),
        'wanderjoin': ('full_scale_benchmark/reproduction/xdb_install/bin/postgres',
                      'full_scale_benchmark/reproduction/xdb_data', 55433),
    }
    if method not in definitions:
        yield
        return
    import psycopg2
    binary, data, port = definitions[method]
    def ready():
        try:
            connection = psycopg2.connect(dbname='postgres', host='/tmp', port=port, connect_timeout=1)
            connection.close()
            return True
        except psycopg2.OperationalError:
            return False
    if ready():
        yield
        return
    binary = str(Path(binary) if Path(binary).is_absolute() else ROOT / binary)
    with Path(log_path).open('w') as log:
        child = subprocess.Popen([binary, '-D', str(ROOT / data), '-k', '/tmp', '-p', str(port),
                                  '-h', ''], stdout=log, stderr=log)
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError(Path(log_path).read_text())
                if ready():
                    break
                time.sleep(.1)
            else:
                raise RuntimeError(f'Estimator server on port {port} did not become ready')
            yield
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                child.wait(timeout=30)
