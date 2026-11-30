"""Local SMTP settings shared by Docker's .env and the native launcher.

Only mail keys are loaded: a desktop launch must retain its own data directory,
private capability and public URL, even if the web installation uses another URL.
"""
from pathlib import Path
import re

from .config import ROOT

MAIL_KEYS=('SUDNEXT_SMTP_HOST','SUDNEXT_SMTP_USER','SUDNEXT_SMTP_PASSWORD')


def mail_environment(environment, path=None):
    result=dict(environment)
    path=Path(path) if path is not None else ROOT/'.env'
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key,separator,value=line.strip().partition('=')
            key=key.strip()
            if separator and key in MAIL_KEYS and key not in result:
                value=value.strip()
                if len(value)>=2 and value[0] in ('"',"'") and value[-1]==value[0]:
                    value=value[1:-1]
                result[key]=value
    return result


def save_mail_config(sender, password, path=None):
    sender=sender.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,}',sender):
        raise ValueError('Укажите полный адрес почты отправителя.')
    # Yandex application passwords use these characters; no dotenv expansion.
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',password):
        raise ValueError('Укажите пароль приложения Яндекс.Почты (без пробелов).')
    path=Path(path) if path is not None else ROOT/'.env'
    values=dict(SUDNEXT_SMTP_HOST='smtp.yandex.ru',SUDNEXT_SMTP_USER=sender,
                SUDNEXT_SMTP_PASSWORD=password)
    lines=path.read_text(encoding='utf-8-sig').splitlines() if path.exists() else []
    updated=[]
    for line in lines:
        if line.strip().partition('=')[0].strip() not in values:
            updated.append(line)
    updated.extend(key+'='+value for key,value in values.items())
    # This local ignored file is never included in the Docker build context.
    path.write_text('\n'.join(updated)+'\n',encoding='utf-8')
