"""Send one explicitly requested diagnostic email to the configured sender itself.

No account, password, reset token or patient data is accessed or changed.
"""
from email.message import EmailMessage
import json
import os
from pathlib import Path
import smtplib
import ssl
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend/src'))
from sudnext.config import ROOT
from sudnext.mailconfig import mail_environment


def main():
    settings=mail_environment(os.environ)
    if not all(settings.get('SUDNEXT_SMTP_'+key) for key in ('HOST','USER','PASSWORD')):
        raise SystemExit('Почта не настроена. Сначала запустите configure_mail.py.')
    message=EmailMessage()
    message['From']=settings['SUDNEXT_SMTP_USER']
    message['To']=settings['SUDNEXT_SMTP_USER']
    message['Subject']='SUD Next: проверка отправки почты'
    message.set_content('Это тест настройки почты SUD Next.\n'
        'Отправка выполняется по защищённому SMTP-соединению.\n'
        'Пароли пользователей и данные исследований не изменялись.\n'
        'Ссылки восстановления будут отправляться по запросу «Забыли пароль?» '
        'на email, зарегистрированный в учётной записи.')
    accepted=False
    try:
        with smtplib.SMTP_SSL(settings['SUDNEXT_SMTP_HOST'],465,timeout=20,
                              context=ssl.create_default_context()) as connection:
            connection.login(settings['SUDNEXT_SMTP_USER'],settings['SUDNEXT_SMTP_PASSWORD'])
            refused=connection.send_message(message)
            accepted=not refused
    except (OSError,smtplib.SMTPException):
        print('Не удалось отправить письмо. Проверьте пароль приложения и доступ SMTP в Яндекс.Почте.')
    output=ROOT/'data/verification/mail'
    output.mkdir(parents=True,exist_ok=True)
    (output/'smtp.json').write_text(json.dumps(dict(
        tls=True,port=465,authentication=accepted,accepted_by_provider=accepted,
        recipient='configured sender only',inbox_verified=False),indent=2),encoding='utf-8')
    if not accepted:raise SystemExit(1)
    print('Яндекс принял тестовое письмо для ящика отправителя. Попадание во «Входящие» отдельно не проверено.')


if __name__=='__main__':main()
