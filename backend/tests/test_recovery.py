"""Email recovery is tested without contacting a real mail provider."""
from pathlib import Path
import os
import re
import smtplib
import ssl
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sudnext import accounts,storage
from sudnext.mailconfig import mail_environment,save_mail_config
from sudnext.security import digest
from sudnext.server import app


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=storage.DATA
        storage.DATA=Path(self.tmp.name);storage.initialize();accounts.initialize()
        accounts.add_account('alice','alice@example.org','original-test-password')
        self.client=TestClient(app)
        self.environment=patch.dict(os.environ,dict(SUDNEXT_SMTP_HOST='smtp.yandex.ru',
            SUDNEXT_SMTP_USER='sender@ya.ru',SUDNEXT_SMTP_PASSWORD='test-only-app-secret',
            SUDNEXT_PUBLIC_URL='http://127.0.0.1:8093'))
        self.environment.start()
        self.smtp=patch.object(accounts.smtplib,'SMTP_SSL');self.connect=self.smtp.start()
        self.mail=self.connect.return_value.__enter__.return_value

    def tearDown(self):
        self.smtp.stop();self.environment.stop();self.client.close()
        storage.DATA=self.old;self.tmp.cleanup()

    def forgot(self,email='alice@example.org'):
        return self.client.post('/api/password/forgot',json={'email':email})

    def delivered_token(self):
        message=self.mail.send_message.call_args.args[0]
        return re.search(r'#reset=([A-Za-z0-9_-]+)',message.get_content()).group(1)

    def test_tls_email_and_full_password_reset_revoke_previous_sessions(self):
        self.assertEqual(self.client.post('/api/login',json=dict(username='alice',password='original-test-password')).status_code,200)
        response=self.forgot('ALICE@example.org')
        self.assertEqual(response.status_code,202)
        self.assertEqual(self.client.get('/api/me').status_code,200)
        args,kwargs=self.connect.call_args
        self.assertEqual(args,('smtp.yandex.ru',465))
        self.assertEqual(kwargs['context'].verify_mode,ssl.CERT_REQUIRED)
        self.assertTrue(kwargs['context'].check_hostname)
        self.mail.login.assert_called_once_with('sender@ya.ru','test-only-app-secret')
        message=self.mail.send_message.call_args.args[0]
        self.assertEqual(message['From'],'sender@ya.ru')
        self.assertEqual(message['To'],'alice@example.org')
        self.assertIn('http://127.0.0.1:8093/#reset=',message.get_content())
        self.assertNotIn('original-test-password',message.get_content())
        token=self.delivered_token()
        self.assertNotIn(token,response.text)
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT token FROM account_resets').fetchone()[0],digest(token))
        body=dict(token=token,password='replacement-test-password')
        self.assertEqual(self.client.post('/api/password/reset',json=body).status_code,200)
        self.assertEqual(self.client.get('/api/me').status_code,401)
        self.assertEqual(self.client.post('/api/password/reset',json=body).status_code,400)
        self.assertEqual(self.client.post('/api/login',json=dict(username='alice',password='original-test-password')).status_code,401)
        self.assertEqual(self.client.post('/api/login',json=dict(username='alice',password='replacement-test-password')).status_code,200)

    def test_unknown_and_disabled_emails_have_the_same_public_response(self):
        existing=self.forgot();sent=self.mail.send_message.call_count
        unknown=self.forgot('missing@example.org')
        with storage.database() as db:db.execute("UPDATE accounts SET disabled=1 WHERE username='alice'")
        disabled=self.forgot()
        self.assertEqual(existing.json(),unknown.json())
        self.assertEqual(existing.json(),disabled.json())
        self.assertEqual(self.mail.send_message.call_count,sent)

    def test_reissued_and_expired_tokens_are_rejected(self):
        self.forgot();old=self.delivered_token()
        self.forgot();new=self.delivered_token()
        self.assertNotEqual(old,new)
        body=dict(token=old,password='replacement-test-password')
        self.assertEqual(self.client.post('/api/password/reset',json=body).status_code,400)
        with storage.database() as db:db.execute('UPDATE account_resets SET expires=0')
        body['token']=new
        self.assertEqual(self.client.post('/api/password/reset',json=body).status_code,400)

    def test_delivery_failure_expires_token_without_logging_secrets(self):
        self.mail.send_message.side_effect=smtplib.SMTPException('sensitive-provider-error')
        with self.assertLogs('sudnext.accounts',level='WARNING') as logged:
            self.assertEqual(self.forgot().status_code,202)
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM account_resets').fetchone()[0],0)
        text=' '.join(logged.output)
        self.assertNotIn('sensitive-provider-error',text)
        self.assertNotIn('alice@example.org',text)
        self.assertNotIn('test-only-app-secret',text)

    def test_failed_delivery_does_not_delete_a_newer_token(self):
        newer=[]
        def fail_after_reissue(message):
            with storage.database() as db:newer.append(accounts.issue_reset(db,'alice'))
            raise OSError('network failed')
        self.mail.send_message.side_effect=fail_after_reissue
        with self.assertLogs('sudnext.accounts',level='WARNING'):self.forgot()
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT token FROM account_resets').fetchone()[0],digest(newer[0]))

    def test_missing_configuration_and_rate_limit(self):
        with patch.dict(os.environ,{'SUDNEXT_SMTP_PASSWORD':''}):
            self.assertEqual(self.forgot().status_code,503)
        self.connect.assert_not_called()
        for _ in range(4):self.assertEqual(self.forgot().status_code,202)
        self.assertEqual(self.forgot().status_code,429)


class LocalMailConfigTests(unittest.TestCase):
    def test_roundtrip_preserves_settings_and_desktop_boundary(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'.env'
            path.write_text('# local\nSUDNEXT_PUBLIC_URL=https://web.example.org\nOTHER=kept\n',encoding='utf-8')
            save_mail_config('Sender@ya.ru','test_app_password',path)
            values=mail_environment({'SUDNEXT_PUBLIC_URL':'http://127.0.0.1:8093',
                'SUDNEXT_DATA':'desktop-data','SUDNEXT_SMTP_HOST':'override.example.org'},path)
            self.assertEqual(values['SUDNEXT_PUBLIC_URL'],'http://127.0.0.1:8093')
            self.assertEqual(values['SUDNEXT_DATA'],'desktop-data')
            self.assertNotIn('OTHER',values)
            self.assertEqual(values['SUDNEXT_SMTP_HOST'],'override.example.org')
            self.assertEqual(values['SUDNEXT_SMTP_USER'],'sender@ya.ru')
            self.assertEqual(values['SUDNEXT_SMTP_PASSWORD'],'test_app_password')
            self.assertIn('OTHER=kept',path.read_text())
            save_mail_config('second@ya.ru','another_app_password',path)
            self.assertEqual(path.read_text().count('SUDNEXT_SMTP_PASSWORD='),1)
            before=path.read_bytes()
            with self.assertRaises(ValueError):save_mail_config('second@ya.ru','bad\nINJECT=value',path)
            self.assertEqual(path.read_bytes(),before)

    def test_quoted_values_and_missing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'.env'
            self.assertEqual(mail_environment({'one':'two'},path),{'one':'two'})
            path.write_text("SUDNEXT_SMTP_USER='sender@ya.ru'\nSUDNEXT_SMTP_PASSWORD=\"test_app_password\"\n",encoding='utf-8')
            self.assertEqual(mail_environment({},path)['SUDNEXT_SMTP_PASSWORD'],'test_app_password')
