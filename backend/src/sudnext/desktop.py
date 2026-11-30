"""Native Qt desktop host with a local backend and a native DICOM folder dialog.

The same typed UI runs inside Qt WebEngine. Docker/Edge are not required. The
backend is private to this process and uses its own persistent data directory.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
from urllib.parse import quote, urlsplit
import zipfile

from PySide6.QtCore import QLockFile, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication,QFileDialog,QMainWindow,QMessageBox,QToolBar,
    QDialog,QFormLayout,QLineEdit,QLabel,QDialogButtonBox)
from .config import ROOT, UPLOAD_LIMIT
from .preferences import Preferences
from .desktop_settings import SettingsDialog
from .desktop_series import SeriesDialog
from .mailconfig import mail_environment


def pack_folder(folder, destination, progress=lambda _:None,selected_files=None):
    """Keep DICOMDIR relative references. Read original files; never modify them."""
    folder = Path(folder).resolve()
    if not folder.is_dir(): raise ValueError('Папка не найдена')
    if Path(destination).resolve().is_relative_to(folder):
        raise ValueError('Временный архив должен находиться вне исходной папки')
    files = []
    total = 0
    entries=os.walk(folder,followlinks=False) if selected_files is None else ((folder,[],[]),)
    for parent, dirs, names in entries:
        base = Path(parent)
        if any((base/d).is_symlink() or bool(getattr((base/d).lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT) for d in dirs):
            raise ValueError('Папка содержит ссылки на другие каталоги')
        paths=[base/name for name in names] if selected_files is None else selected_files
        for path in paths:
            if path.is_symlink() or not path.resolve().is_relative_to(folder):
                raise ValueError('Папка содержит ссылку на внешний файл')
            total += path.stat().st_size
            if total > 8*1024**3 or len(files)>=100000:
                raise ValueError('Папка превышает лимит 8 ГиБ / 100000 файлов')
            files.append(path)
    if not files: raise ValueError('Папка пуста')
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for i,path in enumerate(files):
            archive.write(path,path.relative_to(folder).as_posix())
            progress(f'Подготовка папки: {i+1}/{len(files)} файлов')
    if Path(destination).stat().st_size>UPLOAD_LIMIT:
        raise ValueError('Подготовленный архив превышает 2 ГиБ. Выберите одну серию.')


class FolderImport(QThread):
    progress = Signal(str)
    complete = Signal(str)
    failed = Signal(str)
    selection_requested = Signal(object)
    cancelled = Signal()

    def __init__(self,folder,url,cookie,native_only=True):
        super().__init__(); self.folder=folder; self.url=url; self.cookie=cookie;self.native_only=native_only
        self.selection_ready=threading.Event();self.selected_code=None

    def choose_series(self,candidates):
        self.selection_ready.clear();self.selected_code=None
        self.selection_requested.emit(candidates)
        self.selection_ready.wait()
        return self.selected_code

    def select(self,code):
        self.selected_code=code;self.selection_ready.set()

    def run(self):
        from .dicom_import import source_files,ImportCancelled
        try:
            with tempfile.TemporaryDirectory(prefix='sudnext-import-') as temporary:
                archive = Path(temporary)/'DICOM.zip'
                base,files,report=source_files(self.folder,self.native_only,self.progress.emit,choose=self.choose_series)
                pack_folder(base,archive,self.progress.emit,selected_files=files)
                parts = urlsplit(self.url)
                connection = http.client.HTTPConnection(parts.hostname,parts.port,timeout=120)
                try:
                    connection.putrequest('POST','/api/studies')
                    connection.putheader('Content-Type','application/zip')
                    connection.putheader('Content-Length',str(archive.stat().st_size))
                    connection.putheader('X-Filename',quote(Path(self.folder).name+'.zip'))
                    connection.putheader('Cookie',self.cookie)
                    connection.putheader('Origin',self.url)
                    if report.get('selected_series_code'):connection.putheader('X-Dicom-Series',report['selected_series_code'])
                    connection.endheaders()
                    with archive.open('rb') as stream:
                        total=0
                        for chunk in iter(lambda:stream.read(1024**2),b''):
                            connection.send(chunk);total+=len(chunk)
                            self.progress.emit(f'Импорт в локальное хранилище: {100*total//archive.stat().st_size}%')
                    response=connection.getresponse();value=json.loads(response.read())
                    if response.status!=202: raise ValueError(value.get('detail','Ошибка импорта'))
                    self.complete.emit(value['id'])
                finally: connection.close()
        except ImportCancelled:self.cancelled.emit()
        except Exception as exc: self.failed.emit(str(exc))


class Window(QMainWindow):
    def __init__(self,url,profile_dir,session_cookie,smoke_folder=None,smoke_output=None):
        super().__init__();self.url=url;self.cookie=session_cookie;self.importer=None
        self.preferences=Preferences();self.settings_available=False
        try:self.refresh_preferences()
        except (OSError,ValueError):pass
        self.smoke_folder=smoke_folder;self.smoke_output=smoke_output;self.smoke_started=False
        self.setWindowTitle('SUD Next · Настольное приложение')
        self.resize(1440,900)
        toolbar=QToolBar('Файлы DICOM',self);toolbar.setMovable(False);self.addToolBar(toolbar)
        self.open_action=QAction('Открыть папку DICOM…',self)
        self.open_action.setShortcut(QKeySequence.Open);self.open_action.triggered.connect(self.open_folder)
        toolbar.addAction(self.open_action)
        self.index_action=toolbar.addAction('Открыть DICOMDIR…');self.index_action.triggered.connect(self.open_index)
        self.refresh_action=toolbar.addAction('Обновить');self.refresh_action.triggered.connect(lambda:self.view.reload())
        self.settings_action=toolbar.addAction('Настройки');self.settings_action.setShortcut('Ctrl+,')
        self.settings_action.triggered.connect(self.open_settings);self.settings_action.setEnabled(self.settings_available)
        self.admin_action=toolbar.addAction('Войти как admin');self.admin_action.triggered.connect(self.admin_login)
        self.admin_action.setEnabled(self.settings_available)
        self.export_action=toolbar.addAction('Экспорт изображений');self.export_action.triggered.connect(self.export_images)
        self.guide_action=toolbar.addAction('Инструкция');self.guide_action.triggered.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT/'docs/USER_GUIDE.md'))))
        self.quit_action=toolbar.addAction('Выход');self.quit_action.triggered.connect(self.close)
        self.profile=QWebEngineProfile('sudnext-desktop',self)
        self.profile.setPersistentStoragePath(str(profile_dir/'web'))
        self.profile.setCachePath(str(profile_dir/'cache'))
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.NoPersistentCookies)
        self.profile.downloadRequested.connect(self.save_download)
        self.view=QWebEngineView(self);self.page=QWebEnginePage(self.profile,self.view);self.view.setPage(self.page)
        self.view.settings().setAttribute(QWebEngineSettings.WebGLEnabled,True)
        self.setCentralWidget(self.view)
        self.profile.cookieStore().cookieAdded.connect(self.cookie_added)
        self.profile.cookieStore().cookieRemoved.connect(self.cookie_removed)
        cookie=QNetworkCookie(b'sudnext_session',session_cookie.split('=',1)[1].encode())
        cookie.setPath('/');cookie.setHttpOnly(True)
        self.profile.cookieStore().setCookie(cookie,QUrl(url))
        self.view.loadFinished.connect(self.loaded)
        self.view.setUrl(QUrl(url))
        self.statusBar().showMessage('Локальный профиль · исходные DICOM не изменяются')

    def loaded(self,ok):
        if ok:
            self.page.runJavaScript("window.sudnextDesktop=true;window.dispatchEvent(new Event('sudnext:desktop'));")
            self.apply_preferences()
        if ok and self.smoke_folder and not self.smoke_started:
            self.smoke_started=True
            QTimer.singleShot(1200,lambda:self.import_folder(self.smoke_folder))

    def cookie_added(self,cookie):
        if bytes(cookie.name())==b'sudnext_session':
            self.cookie='sudnext_session='+bytes(cookie.value()).decode()

    def cookie_removed(self,cookie):
        if bytes(cookie.name())==b'sudnext_session' and self.cookie.endswith(bytes(cookie.value()).decode()):
            self.cookie=''

    def open_folder(self):
        folder=QFileDialog.getExistingDirectory(self,'Папка с DICOMDIR или DICOM-сериями',self.preferences.dicom_input)
        if folder:self.import_folder(folder)

    def open_index(self):
        path,_=QFileDialog.getOpenFileName(self,'DICOMDIR',self.preferences.dicom_input,'DICOMDIR (DICOMDIR dicomdir);;Все файлы (*)')
        if path:self.import_folder(path)

    def api(self,path,body=None,method=None):
        request=urllib.request.Request(self.url+'/api/'+path,
            data=json.dumps(body).encode() if body is not None else None,method=method,
            headers={'Cookie':self.cookie,'Content-Type':'application/json','Origin':self.url})
        try:
            with urllib.request.urlopen(request,timeout=8) as response:
                cookie=response.headers.get('Set-Cookie')
                if cookie:
                    self.cookie=cookie.split(';',1)[0]
                    if hasattr(self,'profile'):
                        qt=QNetworkCookie(b'sudnext_session',self.cookie.split('=',1)[1].encode());qt.setPath('/');qt.setHttpOnly(True)
                        self.profile.cookieStore().setCookie(qt,QUrl(self.url))
                return json.load(response)
        except urllib.error.HTTPError as exc:
            try:detail=json.load(exc).get('detail',str(exc))
            except ValueError:detail=str(exc)
            raise ValueError(str(detail)) from exc

    def refresh_preferences(self):
        response=self.api('settings');self.preferences=Preferences.model_validate(response['settings'])
        self.can_edit_detection=response['can_edit_detection'];self.settings_available=True

    def apply_preferences(self):
        en=self.preferences.language=='en'
        for action,ru,english in ((self.open_action,'Открыть папку DICOM…','Open DICOM folder…'),
            (self.index_action,'Открыть DICOMDIR…','Open DICOMDIR…'),(self.refresh_action,'Обновить','Refresh'),
            (self.settings_action,'Настройки','Settings'),(self.admin_action,'Войти как admin','Sign in as admin'),
            (self.export_action,'Экспорт изображений','Export images'),(self.guide_action,'Инструкция','User guide'),
            (self.quit_action,'Выход','Exit')):action.setText(english if en else ru)
        dark=self.preferences.theme=='dark'
        self.setStyleSheet('QMainWindow,QToolBar,QStatusBar{background:#101e2b;color:#e1ecf5} QToolButton{color:#e1ecf5;padding:8px} QToolButton:hover{background:#214052}' if dark else '')
        if self.settings_available:
            value=json.dumps({'theme':self.preferences.theme,'language':self.preferences.language})
            self.page.runJavaScript("localStorage.setItem('sudnext.theme',"+json.dumps(self.preferences.theme)+");window.dispatchEvent(new CustomEvent('sudnext:preferences',{detail:"+value+"}));")

    def open_settings(self):
        try:
            self.refresh_preferences()
            dialog=SettingsDialog(self.preferences,lambda value:self.api('settings',value.model_dump(),'PUT'),self,
                                  can_edit_detection=self.can_edit_detection)
            if dialog.exec()==QDialog.Accepted:
                self.preferences=dialog.value;self.apply_preferences()
                self.statusBar().showMessage('Настройки сохранены. Параметры анализа применяются к новым исследованиям.')
        except (OSError,ValueError) as exc:QMessageBox.warning(self,'Настройки',str(exc))

    def admin_login(self):
        try:
            state=self.api('desktop/admin-state');exists=state['exists']
            if exists and not state['available']:
                raise ValueError('Учётная запись admin отключена или не имеет прав администратора. '
                                 'Необходимо восстановить права локальной учётной записи.')
            dialog=QDialog(self);dialog.setWindowTitle('Администратор SUD Next');form=QFormLayout(dialog)
            form.addRow(QLabel('Вход под логином admin' if exists else 'Создайте пароль локального admin (не менее 12 символов).'))
            password=QLineEdit();password.setEchoMode(QLineEdit.Password);form.addRow('Пароль',password)
            repeat=None
            if not exists:
                repeat=QLineEdit();repeat.setEchoMode(QLineEdit.Password);form.addRow('Повторите пароль',repeat)
            buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);form.addRow(buttons)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
            if dialog.exec()!=QDialog.Accepted:return
            if not exists:
                if password.text()!=repeat.text():raise ValueError('Пароли не совпадают.')
                self.api('desktop/admin',{'password':password.text()})
            response=self.api('login',{'username':'admin','password':password.text()})
            if response.get('requires_password_change'):raise ValueError('Смените пароль через форму входа в приложении.')
            if not response.get('admin'):
                raise ValueError('У учётной записи admin отсутствуют права администратора.')
            self.refresh_preferences();self.view.reload();self.statusBar().showMessage('Выполнен вход под admin.')
        except (OSError,ValueError) as exc:QMessageBox.warning(self,'Администратор',str(exc))

    def export_images(self):
        def download(identity):
            if not identity:QMessageBox.information(self,'Экспорт','Сначала откройте завершённое исследование.');return
            self.page.download(QUrl(self.url+'/api/studies/'+quote(identity)+'/images.zip?format='+self.preferences.image_format))
        self.page.runJavaScript("document.querySelector('.app-shell')?.dataset.studyId || ''",download)

    def import_folder(self,folder):
        if not self.cookie:
            QMessageBox.information(self,'Вход','Войдите в приложение перед импортом.');return
        if self.importer and self.importer.isRunning():return
        self.open_action.setEnabled(False)
        try:self.refresh_preferences()
        except (OSError,ValueError):pass
        self.importer=FolderImport(folder,self.url,self.cookie,self.preferences.native_only)
        self.importer.progress.connect(self.statusBar().showMessage)
        self.importer.failed.connect(self.import_failed)
        self.importer.selection_requested.connect(self.choose_import_series)
        self.importer.cancelled.connect(lambda:self.statusBar().showMessage('Импорт отменён.'))
        self.importer.complete.connect(self.import_complete)
        self.importer.finished.connect(lambda:self.open_action.setEnabled(True))
        self.importer.start()

    def choose_import_series(self,candidates):
        code=None
        try:
            dialog=SeriesDialog(candidates,self,dark=self.preferences.theme=='dark')
            if dialog.exec()==QDialog.Accepted:code=dialog.selected_code()
        finally:self.importer.select(code)

    def import_complete(self,identity):
        self.statusBar().showMessage('Папка импортирована. Выполняется анализ: '+identity)
        self.page.runJavaScript("window.dispatchEvent(new CustomEvent('sudnext:study',{detail:"+json.dumps(identity)+"}));")
        if self.smoke_output:
            self.smoke_identity=identity;self.smoke_timer=QTimer(self)
            self.smoke_timer.timeout.connect(self.check_smoke);self.smoke_timer.start(1200)

    def import_failed(self,message):
        self.statusBar().showMessage(message)
        if self.smoke_output:
            Path(self.smoke_output).with_suffix('.json').write_text(json.dumps({'error':message}),encoding='utf-8')
            self.close()
        else:QMessageBox.warning(self,'Импорт DICOM',message)

    def check_smoke(self):
        request=urllib.request.Request(self.url+'/api/studies/'+self.smoke_identity,headers={'Cookie':self.cookie})
        try:
            with urllib.request.urlopen(request,timeout=4) as response:value=json.load(response)
            if value['state'] not in ('complete','failed','awaiting_series'):return
            self.smoke_timer.stop()
            Path(self.smoke_output).with_suffix('.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
            QTimer.singleShot(1800,self.finish_smoke)
        except OSError:pass

    def finish_smoke(self):
        self.grab().save(str(self.smoke_output))
        self.close()

    def save_download(self,download):
        output=Path(self.preferences.output_folder)
        try:output.mkdir(parents=True,exist_ok=True)
        except OSError as exc:QMessageBox.warning(self,'Экспорт',str(exc));download.cancel();return
        path,_=QFileDialog.getSaveFileName(self,'Сохранить файл',str(output/download.suggestedFileName()))
        if path:
            download.setDownloadDirectory(str(Path(path).parent));download.setDownloadFileName(Path(path).name);download.accept()
        else:download.cancel()

    def closeEvent(self,event):
        if self.importer and self.importer.isRunning():
            self.statusBar().showMessage('Дождитесь окончания импорта папки.');event.ignore();return
        self.view.setPage(QWebEnginePage(self.view));self.page.deleteLater()
        event.accept()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8093)
    parser.add_argument('--data',type=Path,default=ROOT/'data/desktop')
    parser.add_argument('--smoke-folder',type=Path)
    parser.add_argument('--smoke-output',type=Path)
    args=parser.parse_args()
    args.data=args.data.resolve();args.data.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);app.setApplicationName('SUD Next')
    lock=QLockFile(str(args.data/'desktop.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None,'SUD Next','Этот настольный профиль уже открыт.');return 1
    probe=socket.socket()
    try:probe.bind(('127.0.0.1',args.port))
    except OSError:
        QMessageBox.warning(None,'SUD Next',f'Порт {args.port} занят. Закройте предыдущий экземпляр приложения.');return 1
    finally:probe.close()
    token=secrets.token_urlsafe(32);url=f'http://127.0.0.1:{args.port}'
    env=dict(mail_environment(os.environ),SUDNEXT_DATA=str(args.data),SUDNEXT_DESKTOP_TOKEN=token,
             SUDNEXT_PUBLIC_URL=url,PYTHONPATH=str(ROOT/'backend/src'),
             PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1',MPLBACKEND='Agg',
             OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2',
             YOLO_CONFIG_DIR=str(args.data/'runtime/yolo'),MPLCONFIGDIR=str(args.data/'runtime/matplotlib'))
    log=(args.data/'desktop-server.log').open('ab')
    process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1',
                              '--port',str(args.port),'--no-access-log'],env=env,stdout=log,stderr=log,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
        for attempt in range(150):
            if process.poll() is not None:raise RuntimeError('Локальный сервер не запустился; см. desktop-server.log')
            try:
                request=urllib.request.Request(url+'/api/desktop/session',data=b'',method='POST',headers={'X-Desktop-Token':token})
                with urllib.request.urlopen(request,timeout=2) as response:
                    cookie=response.headers['Set-Cookie'].split(';',1)[0]
                break
            except OSError:time.sleep(.2)
        else:raise RuntimeError('Не удалось запустить локальный сервер за 30 секунд')
        window=Window(url,args.data,cookie,args.smoke_folder,args.smoke_output);window.showMaximized()
        if args.smoke_output:QTimer.singleShot(240000,window.close)
        return app.exec()
    except Exception as exc:
        QMessageBox.critical(None,'SUD Next',str(exc));return 1
    finally:
        process.terminate()
        try:process.wait(timeout=20)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        log.close();lock.unlock()


if __name__=='__main__':sys.exit(main())
