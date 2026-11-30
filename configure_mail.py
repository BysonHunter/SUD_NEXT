"""Configure local Yandex SMTP without putting its secret in a command line."""
import argparse
from getpass import getpass
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent/'backend/src'))
from sudnext.mailconfig import save_mail_config


def main():
    parser=argparse.ArgumentParser(description='Настройка Яндекс.Почты для SUD Next')
    parser.add_argument('--sender',help='Полный email отправителя')
    args=parser.parse_args()
    sender=args.sender or input('Email отправителя: ').strip()
    secret=getpass('Пароль приложения Яндекс.Почты: ')
    try:save_mail_config(sender,secret)
    except ValueError as exc:raise SystemExit(str(exc)) from None
    print('Почта сохранена в локальном .env; пароль не выводится.')
    print('Перезапустите настольное приложение и/или выполните docker compose up -d app.')


if __name__=='__main__':main()
