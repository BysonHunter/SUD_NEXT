"""Real Qt recovery flow on a temporary server; mail is captured locally only."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from sudnext.config import ROOT


def serve():
    from sudnext import accounts
    class LocalSMTP:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def login(self,*args):pass
        def send_message(self,message):
            import re
            link=re.search(r'http://[^\s]+/#reset=[A-Za-z0-9_-]+',message.get_content()).group()
            Path(os.environ['SUDNEXT_QA_CAPTURE']).write_text(link,encoding='utf-8')
    accounts.smtplib.SMTP_SSL=LocalSMTP
    import uvicorn
    uvicorn.run('sudnext.server:app',host='127.0.0.1',port=int(os.environ['SUDNEXT_QA_PORT']),access_log=False)


def main():
    from PySide6.QtCore import QTimer,QUrl
    from PySide6.QtWidgets import QApplication
    from sudnext import accounts,storage
    from sudnext.desktop import Window
    output=ROOT/'data/verification/mail';output.mkdir(parents=True,exist_ok=True)
    probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
    url=f'http://127.0.0.1:{port}'
    old=storage.DATA;process=None;errors=[];checks={};stage='open';busy=False;started=time.monotonic()
    old_password=secrets.token_urlsafe(24);new_password=secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix='sudnext-recovery-qa-') as temporary:
        root=Path(temporary);capture=root/'mail-link.txt'
        try:
            storage.DATA=root/'data';storage.initialize();accounts.initialize()
            accounts.add_account('recovery-qa','qa@example.org',old_password)
            env=dict(os.environ,SUDNEXT_DATA=str(storage.DATA),SUDNEXT_QA_CAPTURE=str(capture),
                SUDNEXT_QA_PORT=str(port),SUDNEXT_SMTP_HOST='local-qa.invalid',SUDNEXT_SMTP_USER='sender@example.org',
                SUDNEXT_SMTP_PASSWORD='temporary-test-value',SUDNEXT_PUBLIC_URL=url,
                PYTHONPATH=str(ROOT/'backend/src'),PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1')
            env.pop('SUDNEXT_DESKTOP_TOKEN',None)
            with (output/'ui-server.log').open('wb') as log:
                process=subprocess.Popen([sys.executable,__file__,'--serve'],env=env,stdout=log,stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/api/health',timeout=1).close();break
                    except OSError:time.sleep(.15)
                else:raise RuntimeError('Temporary server did not start')
                app=QApplication(sys.argv[:1]);window=Window(url,output/'qt-profile','sudnext_session=invalid-qa-session')
                window.showMaximized()
                def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
                def shot(name):window.grab().save(str(output/(name+'.png')))
                def submit(fields):
                    code=';'.join('document.querySelector('+json.dumps('[name="'+key+'"]')+').value='+json.dumps(value)
                                  for key,value in fields.items())
                    js(code+";document.querySelector('.account-card button.primary').click()")
                def inspect(raw):
                    nonlocal stage,busy
                    try:
                        state=json.loads(raw)
                        if time.monotonic()-started>70:raise RuntimeError('Timeout at '+stage)
                        if stage=='open' and state.get('title')=='Вход в SUD Next':
                            js("[...document.querySelectorAll('.account-links button')].find(x=>x.textContent==='Забыли пароль?').click()")
                            stage='forgot'
                        elif stage=='forgot' and state.get('title')=='Восстановление пароля':
                            shot('forgot');submit({'email':'qa@example.org'});stage='mail'
                        elif stage=='mail' and capture.is_file() and 'Если адрес зарегистрирован' in state.get('message',''):
                            checks['uniform_acknowledgement']=True
                            window.view.setUrl(QUrl(capture.read_text(encoding='utf-8')));stage='reset'
                        elif stage=='reset' and state.get('confirmation'):
                            shot('new-password');submit({'password':new_password,'confirmation':'mismatched-qa-password'})
                            stage='mismatch'
                        elif stage=='mismatch' and 'Пароли не совпадают' in state.get('message',''):
                            checks['password_confirmation']=True
                            submit({'password':new_password,'confirmation':new_password});stage='login'
                        elif stage=='login' and 'Пароль установлен' in state.get('message',''):
                            checks['reset_completed']=True
                            submit({'username':'recovery-qa','password':old_password});stage='old'
                        elif stage=='old' and 'Неверный логин или пароль' in state.get('message',''):
                            checks['old_password_rejected']=True
                            submit({'username':'recovery-qa','password':new_password});stage='new'
                        elif stage=='new' and state.get('workspace'):
                            assert window.api('me')['username']=='recovery-qa'
                            checks['new_password_login']=True
                            checks['fragment_removed']=not state.get('hash')
                            shot('signed-in');stage='done';timer.stop();window.close()
                    except Exception as exc:
                        errors.append(repr(exc));checks['last_ui']=state
                        shot('failure');timer.stop();window.close()
                    finally:busy=False
                def poll():
                    nonlocal busy
                    if busy:return
                    busy=True
                    js("JSON.stringify({title:document.querySelector('.account-card h1')?.textContent,message:document.querySelector('[role=status]')?.textContent||'',confirmation:!!document.querySelector('[name=confirmation]'),workspace:!!document.querySelector('.app-shell'),hash:location.hash})",inspect)
                timer=QTimer(window);timer.timeout.connect(poll);timer.start(700)
                QTimer.singleShot(75000,window.close);app.exec()
                assert stage=='done' and not errors,(stage,errors)
        finally:
            if process:
                process.terminate()
                try:process.wait(timeout=15)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            storage.DATA=old
            (output/'ui.json').write_text(json.dumps(dict(stage=stage,checks=checks,errors=errors),
                ensure_ascii=False,indent=2),encoding='utf-8')
    print('Real Qt password recovery, confirmation, rejected old password and new login: PASS')


if __name__=='__main__':
    if '--serve' in sys.argv:serve()
    else:main()
