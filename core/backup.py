import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

from django.conf import settings

_MYSQL_BACKUP_LOCK = threading.Lock()
_MYSQL_RETRY_SECONDS = 30 * 60


def run_auto_backup():
    engine = (
        settings.DATABASES['default']
        .get('ENGINE', '')
    )

    if 'sqlite' not in engine:
        return

    db_path = (
        settings.DATABASES['default']
        .get('NAME')
    )

    if not db_path or not os.path.exists(str(db_path)):
        return

    backup_dir = os.path.expanduser('~/backups')

    os.makedirs(backup_dir, exist_ok=True)

    today = date.today().strftime('%Y%m%d')

    dest_path = os.path.join(
        backup_dir,
        f'db_{today}.sqlite3'
    )

    if os.path.exists(dest_path):
        return

    try:
        source = sqlite3.connect(str(db_path))
        dest = sqlite3.connect(dest_path)

        with dest:
            source.backup(dest)

        dest.close()
        source.close()
    except Exception:
        return

    backups = sorted(
        f
        for f in os.listdir(backup_dir)
        if f.startswith('db_') and f.endswith('.sqlite3')
    )

    for old in backups[:-30]:
        try:
            os.remove(
                os.path.join(backup_dir, old)
            )
        except OSError:
            pass


def _mysql_backup_due():
    root = Path(os.path.expanduser('~/backups'))
    marker = root / '.last_success'
    try:
        if marker.exists() and marker.read_text().strip()[:10] == date.today().isoformat():
            return False
    except OSError:
        pass
    attempt = root / '.last_attempt'
    try:
        if attempt.exists() and time.time() - attempt.stat().st_mtime < _MYSQL_RETRY_SECONDS:
            return False
    except OSError:
        pass
    return True


def _run_mysql_backup_thread(root, script):
    try:
        subprocess.run(
            [sys.executable, str(script)],
            cwd=str(script.parent.parent),
            capture_output=True,
            text=True,
            timeout=600,
        )
    except Exception:
        pass
    finally:
        _MYSQL_BACKUP_LOCK.release()


def run_mysql_auto_backup():
    root = Path(os.path.expanduser('~/backups'))
    script = Path(settings.BASE_DIR) / 'scripts' / 'backup_db.py'
    if not script.exists():
        return
    if not _mysql_backup_due():
        return
    if not _MYSQL_BACKUP_LOCK.acquire(blocking=False):
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / '.last_attempt').write_text(str(time.time()))
        threading.Thread(
            target=_run_mysql_backup_thread,
            args=(root, script),
            daemon=True,
        ).start()
    except Exception:
        _MYSQL_BACKUP_LOCK.release()


class AutoBackupMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        response = self.get_response(request)

        if response.status_code < 500:
            engine = settings.DATABASES['default'].get('ENGINE', '')
            if 'sqlite' in engine:
                run_auto_backup()
            else:
                run_mysql_auto_backup()

        return response