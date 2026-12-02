"""Exclusive destructive operations for the supported single-process API."""
import json
import shutil
import threading
from fastapi import HTTPException
from starlette.responses import JSONResponse
from . import storage


class DeletionBoundary:
    """Keep deletion exclusive through the full ASGI response, including downloads.

    This is deliberately conservative: active API calls must finish first.
    The queue worker is separately protected by the transactional state check.
    """
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.active = 0
        self.deleting = False

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        if scope['type'] != 'http' or not path.startswith('/api/'):
            return await self.app(scope, receive, send)
        exclusive = scope['method'] == 'DELETE' and (
            path.startswith('/api/admin/users/') or path.endswith('/permanent'))
        with self.lock:
            blocked = self.deleting or (exclusive and self.active != 0)
            if not blocked:
                if exclusive: self.deleting = True
                else: self.active += 1
        if blocked:
            return await JSONResponse({'detail': 'Дождитесь завершения активных запросов и повторите операцию.'}, status_code=409)(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            with self.lock:
                if exclusive: self.deleting = False
                else: self.active -= 1


TERMINAL = ('complete', 'failed', 'cancelled', 'archived')


def erase_tree(category, identity):
    storage.study_dir(identity)  # validate UUID
    base = storage.DATA / category
    if base.is_symlink() or base.resolve().parent != storage.DATA.resolve():
        raise OSError('Unsafe managed directory')
    path = base / identity
    if path.is_symlink():
        raise OSError('Unsafe managed study directory')
    if path.exists(): shutil.rmtree(path)


def owned_uploads(username):
    from . import chunked_upload as cu
    result = []
    for path in cu.base().iterdir():
        if not path.is_dir() or path.is_symlink(): continue
        try:
            storage.study_dir(path.name)
            data = json.loads((path / 'session.json').read_text(encoding='utf-8'))
        except (ValueError, FileNotFoundError): continue
        if data.get('owner') == username: result.append(path.name)
    return result


def delete_user(username):
    from . import chunked_upload as cu
    from .viewer import volume_for
    # Disable first; on filesystem failure, access stays revoked and deletion is retryable.
    with cu.LOCK:
        if cu.ACTIVE or cu.FINALIZING:
            raise HTTPException(409, 'Дождитесь окончания передачи архивов.')
        with storage.database() as db:
            db.execute('BEGIN IMMEDIATE')
            user = db.execute('SELECT * FROM accounts WHERE username=? AND admin=0', (username,)).fetchone()
            if user is None: raise HTTPException(404, 'Пользователь не найден.')
            rows = db.execute('SELECT id,state FROM studies WHERE owner=?', (username,)).fetchall()
            if any(row['state'] not in TERMINAL for row in rows):
                raise HTTPException(409, 'Сначала завершите или отмените задания пользователя.')
            ids = {row['id'] for row in rows}
            pending = owned_uploads(username)
            for identity in pending:
                row = db.execute('SELECT owner FROM studies WHERE id=?', (identity,)).fetchone()
                if row is not None and row['owner'] != username:
                    raise HTTPException(409, 'Конфликт владельца загрузки; требуется проверка хранилища.')
            db.execute('UPDATE accounts SET disabled=1,deletion_pending=1 WHERE username=?', (username,))
            db.execute('DELETE FROM account_sessions WHERE username=?', (username,))
            db.execute('DELETE FROM account_resets WHERE username=?', (username,))
        volume_for.cache_clear()
        try:
            for identity in ids.union(pending):
                erase_tree('studies', identity)
                erase_tree('archive', identity)
            # Keep manifests until the study directories have been removed.
            for identity in pending: erase_tree('chunk_uploads', identity)
        except OSError as exc:
            raise HTTPException(500, 'Удаление файлов не завершено. Аккаунт заблокирован; повторите удаление.') from exc
        with storage.database() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('PRAGMA secure_delete=ON')
            db.execute('DELETE FROM reviews WHERE study_id IN (SELECT id FROM studies WHERE owner=?)', (username,))
            db.execute('DELETE FROM studies WHERE owner=?', (username,))
            db.execute('UPDATE studies SET requested_by=NULL WHERE requested_by=?', (username,))
            from .security import digest
            db.execute('DELETE FROM account_attempts WHERE key IN (?,?) OR (key LIKE ? AND substr(key,-length(?))=?)',
                       ('change:'+username, 'forgot:'+digest(user['email'].lower()) if user['email'] else '', 'login:%', ':'+username, ':'+username))
            db.execute('DELETE FROM accounts WHERE username=?', (username,))
    return {'ok': True}


def delete_study(identity):
    from . import chunked_upload as cu
    from .viewer import volume_for
    with cu.LOCK:
        with storage.database() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT owner,state FROM studies WHERE id=?',(identity,)).fetchone()
            if row is None: raise HTTPException(404,'Исследование не найдено')
            if row['state'] not in TERMINAL: raise HTTPException(409,'Дождитесь завершения обработки')
            db.execute('UPDATE studies SET deletion_pending=1 WHERE id=?',(identity,))
        volume_for.cache_clear()
        try:
            erase_tree('studies',identity)
            erase_tree('archive',identity)
            erase_tree('chunk_uploads',identity)
        except OSError as exc:
            raise HTTPException(500,'Удаление не завершено. Повторите операцию.') from exc
        with storage.database() as db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('DELETE FROM reviews WHERE study_id=?',(identity,))
            db.execute('DELETE FROM studies WHERE id=?',(identity,))
    return {'ok':True}
