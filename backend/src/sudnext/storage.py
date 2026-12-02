"""Managed study files and a transactional local queue; original runs are immutable."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4
from .config import DATA


def now(): return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_name(path.name+'.'+uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    try:
        # On Windows a concurrent status reader or antivirus can briefly keep
        # the destination open without delete sharing. Keep publication atomic.
        for attempt in range(30):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt==29: raise
                time.sleep(.02)
    finally:
        temporary.unlink(missing_ok=True)


def digest_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024**2),b''): h.update(chunk)
    return h.hexdigest()


@contextmanager
def database():
    DATA.mkdir(parents=True,exist_ok=True)
    con = sqlite3.connect(DATA/'sudnext.sqlite',timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA journal_mode=WAL')
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally: con.close()


def initialize():
    with database() as con:
        con.execute('''CREATE TABLE IF NOT EXISTS studies (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL,
            created TEXT NOT NULL, error TEXT, revision INTEGER NOT NULL DEFAULT 0)''')
        con.execute('''CREATE TABLE IF NOT EXISTS reviews (
            study_id TEXT NOT NULL REFERENCES studies(id), revision INTEGER NOT NULL,
            stone_id TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL,
            PRIMARY KEY(study_id,revision))''')
        columns = {row['name'] for row in con.execute('PRAGMA table_info(reviews)')}
        if 'undoes' not in columns: con.execute('ALTER TABLE reviews ADD COLUMN undoes INTEGER')
        study_columns={row['name'] for row in con.execute('PRAGMA table_info(studies)')}
        for name,kind in [('analysis_root','TEXT'),('parent_id','TEXT'),
                          ('analysis_version','INTEGER NOT NULL DEFAULT 1'),('requested_by','TEXT'),('deletion_pending','INTEGER NOT NULL DEFAULT 0')]:
            if name not in study_columns:con.execute(f'ALTER TABLE studies ADD COLUMN {name} {kind}')
        con.execute('CREATE UNIQUE INDEX IF NOT EXISTS analysis_versions ON studies(analysis_root,analysis_version) WHERE analysis_root IS NOT NULL')


def study_dir(study_id):
    try:
        if str(__import__('uuid').UUID(study_id)) != study_id: raise ValueError()
    except (ValueError,TypeError): raise ValueError('Invalid study ID')
    return DATA/'studies'/study_id


def create_study(name,state='uploading',owner=None):
    initialize()
    identity = str(uuid4())
    root = study_dir(identity)
    root.mkdir(parents=True,exist_ok=False)
    with database() as con:
        if owner is None:
            columns = {row['name'] for row in con.execute('PRAGMA table_info(studies)')}
            if 'owner' in columns:
                owner = next((row['username'] for row in con.execute('SELECT username FROM accounts WHERE admin=1 ORDER BY username LIMIT 1')),None)
        if owner is None:
            con.execute('INSERT INTO studies(id,name,state,created) VALUES(?,?,?,?)',
                        (identity,name[:180],state,now()))
        else:
            con.execute('INSERT INTO studies(id,name,state,created,owner) VALUES(?,?,?,?,?)',
                        (identity,name[:180],state,now(),owner))
    return identity,root


def studies():
    with database() as con:
        return [dict(row) for row in con.execute('SELECT * FROM studies ORDER BY created DESC')]


def next_analysis_version(study):
    family=study['analysis_root'] or study['id']
    with database() as con:
        latest=con.execute('SELECT MAX(analysis_version) FROM studies WHERE COALESCE(analysis_root,id)=?',(family,)).fetchone()[0]
    return (latest or 1)+1


def reserve_analysis_version(identity,actor,expected_version):
    """Allocate a lineage/version and queue slot together; workers ignore uploading."""
    created=str(uuid4());root=study_dir(created);made_directory=False
    try:
        with database() as con:
            con.execute('BEGIN IMMEDIATE')
            row=con.execute('SELECT * FROM studies WHERE id=?',(identity,)).fetchone()
            if row is None:raise KeyError(identity)
            if not actor['admin'] and (row['owner']!=actor['username']):
                raise KeyError(identity)
            if row['state'] not in ('complete','failed','cancelled','archived'):
                raise RuntimeError('Дождитесь завершения текущего анализа.')
            family=row['analysis_root'] or identity
            latest=con.execute('SELECT MAX(analysis_version) FROM studies WHERE COALESCE(analysis_root,id)=?',(family,)).fetchone()[0]
            if expected_version!=(latest or 1)+1:
                raise RuntimeError('Уже создана новая версия. Обновите параметры повторного анализа.')
            pending=('uploading','queued','running','cancelling','awaiting_series')
            if con.execute('SELECT 1 FROM studies WHERE COALESCE(analysis_root,id)=? AND state IN (?,?,?,?,?)',
                           (family,*pending)).fetchone():
                raise RuntimeError('Повторный анализ этого исследования уже выполняется.')
            if con.execute("SELECT count(*) FROM studies WHERE state IN ('queued','running','uploading')").fetchone()[0]>=3:
                raise RuntimeError('Дождитесь завершения текущих заданий.')
            root.mkdir(parents=True,exist_ok=False)
            made_directory=True
            con.execute('''INSERT INTO studies(id,name,state,created,owner,analysis_root,parent_id,analysis_version,requested_by)
                VALUES(?,?,'uploading',?,?,?,?,?,?)''',
                (created,row['name'],now(),row['owner'] or actor['username'],family,identity,expected_version,actor['username']))
        return created,root
    except BaseException:
        if made_directory:root.rmdir()  # Only this newly allocated, still-empty UUID.
        raise


def get_study(identity):
    with database() as con:
        row = con.execute('SELECT * FROM studies WHERE id=?',(identity,)).fetchone()
    if row is None: raise KeyError(identity)
    value = dict(row)
    path = study_dir(identity)/'progress.json'
    if path.exists():
        try: value['progress'] = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError,OSError): pass
    return value


def state(identity,value,error=None):
    with database() as con:
        con.execute('UPDATE studies SET state=?,error=? WHERE id=?',(value,error,identity))


def decisions(identity):
    with database() as con:
        rows = con.execute('SELECT * FROM reviews WHERE study_id=? ORDER BY revision',(identity,)).fetchall()
    current = {}
    for row in rows: current[row['stone_id']] = row['status']
    return current,[dict(row) for row in rows]


def review(identity,stone_id,status,expected_revision,undoes=None):
    if status not in ('unreviewed','confirmed','excluded'): raise ValueError('Invalid review status')
    with database() as con:
        con.execute('BEGIN IMMEDIATE')
        changed = con.execute('UPDATE studies SET revision=revision+1 WHERE id=? AND revision=?',
                              (identity,expected_revision)).rowcount
        if not changed: raise RuntimeError('Результат уже изменён. Обновите страницу.')
        con.execute('INSERT INTO reviews(study_id,revision,stone_id,status,created,undoes) VALUES(?,?,?,?,?,?)',
                    (identity,expected_revision+1,stone_id,status,now(),undoes))
    return expected_revision+1


def undo_review(identity,expected_revision):
    _,events=decisions(identity)
    undone={event['undoes'] for event in events if event['undoes'] is not None}
    target=next((e for e in reversed(events) if e['undoes'] is None and e['revision'] not in undone),None)
    if target is None: raise ValueError('Нет действий для отмены')
    previous=next((e['status'] for e in reversed(events)
                   if e['revision']<target['revision'] and e['stone_id']==target['stone_id']),'unreviewed')
    return review(identity,target['stone_id'],previous,expected_revision,undoes=target['revision'])
