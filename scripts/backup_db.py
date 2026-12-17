#!/usr/bin/env python3
"""Daily database backup for Business Insights.

Creates a gzipped SQL dump and stores it in:
    ~/backups/latest/backup_latest.sql.gz   (overwritten every run)
    ~/backups/daily/db_YYYYMMDD.sql.gz      (kept for last 30 days)
    ~/backups/monthly/db_YYYY-MM.sql.gz     (one file per month, permanent)

Then uploads the same files to Google Drive via rclone:
    remote : gdrive (override with RCLONE_REMOTE)
    folder : Business Insights Backups (override with BACKUP_DRIVE_FOLDER)

Usage:
    python3 scripts/backup_db.py               # backup + Drive upload
    python3 scripts/backup_db.py --no-upload   # backup only (local test)

Works with MySQL (production, default) and SQLite (DB_ENGINE=sqlite).
Stdlib only — no Django/venv needed, so it runs from any Python 3.
"""

import argparse
import gzip
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BACKUP_ROOT = Path(os.path.expanduser('~/backups'))
LATEST_DIR = BACKUP_ROOT / 'latest'
DAILY_DIR = BACKUP_ROOT / 'daily'
MONTHLY_DIR = BACKUP_ROOT / 'monthly'
LOG_FILE = BACKUP_ROOT / 'backup.log'
SUCCESS_MARKER = BACKUP_ROOT / '.last_success'

KEEP_DAILY_DAYS = 30
DEFAULT_DRIVE_FOLDER = 'Business Insights Backups'


def log(message):
    line = f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}'
    print(line)
    try:
        BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, 'a') as fh:
            fh.write(line + '\n')
    except OSError:
        pass


def load_env():
    """Read KEY=VALUE pairs from project .env (existing env wins)."""
    env_file = BASE_DIR / '.env'
    if not env_file.exists():
        return
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, value = line.partition('=')
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def dump_mysql(dest_gz):
    name = os.environ.get('DB_NAME', '')
    user = os.environ.get('DB_USER', '')
    password = os.environ.get('DB_PASSWORD', '')
    host = os.environ.get('DB_HOST', '')
    port = os.environ.get('DB_PORT', '3306') or '3306'
    if not (name and user):
        raise RuntimeError('DB_NAME / DB_USER missing — check .env')

    cmd = [
        'mysqldump',
        '--single-transaction', '--quick',
        '--default-character-set=utf8mb4',
        '--no-tablespaces',
        '-h', host, '-P', port, '-u', user, name,
    ]
    tmp = dest_gz.with_suffix('.tmp')
    env = dict(os.environ, MYSQL_PWD=password)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
    except FileNotFoundError:
        raise RuntimeError('mysqldump binary not found on this server')

    with gzip.open(tmp, 'wb') as gz:
        shutil.copyfileobj(proc.stdout, gz, length=1024 * 1024)
    stderr = proc.stderr.read().decode('utf-8', 'replace')
    code = proc.wait()
    if code != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f'mysqldump failed (exit {code}): {stderr.strip()[:500]}'
        )
    tmp.replace(dest_gz)


def dump_sqlite(dest_gz):
    db_path = os.environ.get('DB_NAME') or str(BASE_DIR / 'db.sqlite3')
    if not os.path.exists(db_path):
        raise RuntimeError(f'SQLite DB not found: {db_path}')
    tmp_db = dest_gz.with_suffix('.tmpdb')
    tmp = dest_gz.with_suffix('.tmp')
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(tmp_db)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    with open(tmp_db, 'rb') as fh, gzip.open(tmp, 'wb') as gz:
        shutil.copyfileobj(fh, gz, length=1024 * 1024)
    tmp_db.unlink(missing_ok=True)
    tmp.replace(dest_gz)


def make_dump(dest_gz):
    engine = os.environ.get('DB_ENGINE', 'mysql') or 'mysql'
    if engine == 'sqlite':
        dump_sqlite(dest_gz)
    else:
        dump_mysql(dest_gz)


def prune_daily(today, keep_days):
    cutoff = today - timedelta(days=keep_days)
    removed = []
    for path in sorted(DAILY_DIR.glob('db_*.sql.gz')):
        stem = path.name[len('db_'):-len('.sql.gz')]
        try:
            backup_day = datetime.strptime(stem, '%Y%m%d').date()
        except ValueError:
            continue
        if backup_day < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    return removed


def find_rclone():
    candidates = [
        os.environ.get('RCLONE_BIN'),
        shutil.which('rclone'),
        os.path.expanduser('~/rclone'),
        os.path.expanduser('~/bin/rclone'),
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def drive_target(folder, subpath):
    remote = os.environ.get('RCLONE_REMOTE', 'gdrive')
    return f'{remote}:{folder}/{subpath}'


def upload(local_path, folder, subpath):
    rclone = find_rclone()
    if not rclone:
        raise RuntimeError('rclone not installed/configured — Drive upload skipped')
    res = subprocess.run(
        [rclone, 'copyto', str(local_path), drive_target(folder, subpath)],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f'rclone copyto failed: {res.stderr.strip()[:400]}')


def prune_remote_daily(folder, keep_days):
    rclone = find_rclone()
    if not rclone:
        return
    subprocess.run(
        [rclone, 'delete', '--min-age', f'{keep_days}d',
         drive_target(folder, 'daily')],
        capture_output=True, text=True,
    )


def run_backup(upload_enabled=True, keep_days=KEEP_DAILY_DAYS):
    load_env()
    today = date.today()
    for folder in (LATEST_DIR, DAILY_DIR, MONTHLY_DIR):
        folder.mkdir(parents=True, exist_ok=True)

    day_name = f'db_{today:%Y%m%d}.sql.gz'
    month_name = f'db_{today:%Y-%m}.sql.gz'
    daily_path = DAILY_DIR / day_name
    latest_path = LATEST_DIR / 'backup_latest.sql.gz'
    monthly_path = MONTHLY_DIR / month_name

    make_dump(daily_path)
    log(f'Dump ready: {daily_path} ({daily_path.stat().st_size} bytes)')

    tmp = latest_path.with_suffix('.tmp')
    shutil.copyfile(daily_path, tmp)
    tmp.replace(latest_path)

    created_month = False
    if not monthly_path.exists():
        tmp = monthly_path.with_suffix('.tmp')
        shutil.copyfile(daily_path, tmp)
        tmp.replace(monthly_path)
        created_month = True

    removed = prune_daily(today, keep_days)
    if removed:
        log(f'Pruned old daily backups: {", ".join(removed)}')

    if not upload_enabled:
        log('Drive upload skipped (--no-upload)')
        try:
            SUCCESS_MARKER.write_text(datetime.now().isoformat(timespec='seconds'))
        except OSError:
            pass
        return 0

    drive_folder = os.environ.get('BACKUP_DRIVE_FOLDER', DEFAULT_DRIVE_FOLDER)
    # monthly file local me sirf ek baar banti hai (month ki first snapshot);
    # upload har run pe karo taaki pichhla failed upload self-heal ho jaye.
    to_upload = [
        (daily_path, f'daily/{day_name}'),
        (latest_path, 'latest/backup_latest.sql.gz'),
        (monthly_path, f'monthly/{month_name}'),
    ]
    try:
        for local_path, subpath in to_upload:
            upload(local_path, drive_folder, subpath)
        prune_remote_daily(drive_folder, keep_days)
        log(f'Uploaded to Drive: {drive_folder} ({len(to_upload)} file(s))')
    except Exception as exc:
        log(f'WARNING: Drive upload failed: {exc}')
        return 0
    try:
        SUCCESS_MARKER.write_text(datetime.now().isoformat(timespec='seconds'))
    except OSError:
        pass
    return 0


def main():
    parser = argparse.ArgumentParser(description='Business Insights daily DB backup')
    parser.add_argument('--no-upload', action='store_true',
                        help='only write local dump files, skip Google Drive')
    parser.add_argument('--keep-days', type=int, default=KEEP_DAILY_DAYS,
                        help='daily backups to keep (default 30)')
    args = parser.parse_args()
    try:
        return run_backup(upload_enabled=not args.no_upload,
                          keep_days=args.keep_days)
    except Exception as exc:
        log(f'ERROR: backup failed: {exc}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
