"""Accounts, confidential sessions and password recovery for the local deployment."""
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from email.message import EmailMessage
from getpass import getpass

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field

from . import storage
from .security import digest, password_hash, password_matches

router = APIRouter(prefix="/api")
COOKIE = "sudnext_session"
PUBLIC = {"/api/health", "/api/login", "/api/register", "/api/password/forgot", "/api/password/reset", "/api/logout", "/api/desktop/session"}
CONSENT = "Согласен на обработку логина и email для работы учётной записи."
DUMMY_HASH = password_hash(secrets.token_urlsafe(24))


def initialize():
    with storage.database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY, email TEXT UNIQUE, password TEXT NOT NULL,
            admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0,
            consent_at TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS account_sessions (
            token TEXT PRIMARY KEY, username TEXT NOT NULL, expires REAL NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS account_resets (
            token TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, expires REAL NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS account_attempts (
            key TEXT PRIMARY KEY, since REAL NOT NULL, count INTEGER NOT NULL)""")
        account_columns = {row['name'] for row in db.execute('PRAGMA table_info(accounts)')}
        if 'deletion_pending' not in account_columns:
            db.execute('ALTER TABLE accounts ADD COLUMN deletion_pending INTEGER NOT NULL DEFAULT 0')
        if 'reset_required' not in account_columns:
            db.execute('ALTER TABLE accounts ADD COLUMN reset_required INTEGER NOT NULL DEFAULT 0')
        columns = {row["name"] for row in db.execute("PRAGMA table_info(studies)")}
        if "owner" not in columns:
            db.execute("ALTER TABLE studies ADD COLUMN owner TEXT")
        if "removed_at" not in columns:
            db.execute("ALTER TABLE studies ADD COLUMN removed_at TEXT")
        if "archived_at" not in columns:
            db.execute("ALTER TABLE studies ADD COLUMN archived_at TEXT")


def limit(key, maximum, interval=900):
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        old = db.execute("SELECT since,count FROM account_attempts WHERE key=?", (key,)).fetchone()
        if old and now-old["since"] < interval:
            if old["count"] >= maximum:
                raise HTTPException(429, "Слишком много попыток. Попробуйте позже.")
            db.execute("UPDATE account_attempts SET count=count+1 WHERE key=?", (key,))
        else:
            db.execute("INSERT OR REPLACE INTO account_attempts VALUES(?,?,1)", (key,now))


def actor(request):
    token = request.cookies.get(COOKIE, "")
    if not token or len(token)>128:
        return None
    with storage.database() as db:
        row = db.execute("""SELECT a.username,a.admin,a.email FROM accounts AS a
            JOIN account_sessions AS s ON s.username=a.username
            WHERE s.token=? AND s.expires>? AND a.disabled=0 AND a.reset_required=0""", (digest(token),time.time())).fetchone()
    if row is None: return None
    return dict(row,local_profile=bool(os.environ.get('SUDNEXT_DESKTOP_TOKEN')) and row['username']=='desktop')


def require_admin(request):
    user = request.state.actor
    if not user or not user["admin"]:
        raise HTTPException(403, "Доступно администратору")
    return user


def add_account(username, email, password, admin=False):
    username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,40}",username):
        raise HTTPException(422, "Логин: 3–40 латинских букв, цифр, точек, дефисов или подчёркиваний.")
    if username in ('admin','desktop') and not admin:
        raise HTTPException(409,'Этот логин зарезервирован системой.')
    try:
        stored = password_hash(password)
        with storage.database() as db:
            db.execute("INSERT INTO accounts(username,email,password,admin,consent_at) VALUES(?,?,?,?,?)",
                       (username,email.lower() if email else None,stored,int(admin),None if admin else storage.now()))
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409,"Логин или email уже используется.") from exc


class Credentials(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=128)


class Registration(Credentials):
    email: EmailStr
    consent: bool


class Passwords(BaseModel):
    current: str = Field(max_length=128)
    password: str = Field(min_length=12,max_length=128)


class Recovery(BaseModel):
    email: EmailStr


class Reset(BaseModel):
    token: str = Field(max_length=128)
    password: str = Field(min_length=12,max_length=128)


class EmailChange(BaseModel):
    email: EmailStr


@router.get("/me")
def me(request: Request):
    return request.state.actor


@router.post("/register",status_code=201)
def register(request: Request,body: Registration):
    limit("register:"+request.client.host,10)
    if not body.consent:
        raise HTTPException(422,CONSENT)
    add_account(body.username,body.email,body.password)
    return {"registered":True}


@router.post("/login")
def login(request: Request,body: Credentials,response: Response):
    username = body.username.strip().lower()
    key = "login:"+request.client.host+":"+username
    limit("login-ip:"+request.client.host,60)
    limit(key,12)
    with storage.database() as db:
        user = db.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
    if not password_matches(body.password,user["password"] if user else DUMMY_HASH) or not user or user["disabled"]:
        raise HTTPException(401,"Неверный логин или пароль.")
    if user['reset_required']:
        with storage.database() as db:
            token = issue_reset(db,username)
        return {'requires_password_change':True,'reset_token':token}
    token = secrets.token_urlsafe(32)
    with storage.database() as db:
        db.execute("DELETE FROM account_attempts WHERE key=?", (key,))
        db.execute("DELETE FROM account_sessions WHERE expires<=?", (time.time(),))
        db.execute("""INSERT INTO account_sessions SELECT ?,username,? FROM accounts
                   WHERE username=? AND password=? AND disabled=0 AND reset_required=0""",
                   (digest(token),time.time()+43200,username,user["password"]))
    response.set_cookie(COOKIE,token,max_age=43200,httponly=True,samesite="strict",secure=request.url.scheme=="https")
    return {"username":username,"admin":bool(user["admin"])}


@router.post("/logout")
def logout(request: Request,response: Response):
    with storage.database() as db:
        db.execute("DELETE FROM account_sessions WHERE token=?", (digest(request.cookies.get(COOKIE,"")),))
    response.delete_cookie(COOKIE)
    return {"ok":True}


def set_password(db,user,stored):
    db.execute("UPDATE accounts SET password=?,reset_required=0 WHERE username=?", (stored,user))
    db.execute("DELETE FROM account_sessions WHERE username=?", (user,))
    db.execute("DELETE FROM account_resets WHERE username=?", (user,))


@router.post("/me/password")
def change_password(request: Request,body: Passwords):
    username = request.state.actor["username"]
    limit("change:"+username,12)
    stored = password_hash(body.password)
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT password FROM accounts WHERE username=?", (username,)).fetchone()
        if not password_matches(body.current,row["password"]):
            raise HTTPException(403,"Неверный текущий пароль.")
        set_password(db,username,stored)
    return {"ok":True}


def issue_reset(db,username):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM account_resets WHERE username=?", (username,))
    db.execute("INSERT INTO account_resets VALUES(?,?,?)", (digest(token),username,time.time()+1800))
    return token


def mail_reset(address):
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT username FROM accounts WHERE email=? AND disabled=0", (address,)).fetchone()
        if not user:
            return False
        token = issue_reset(db,user["username"])
    message = EmailMessage()
    message["From"] = os.environ["SUDNEXT_SMTP_USER"]
    message["To"] = address
    message["Subject"] = "SUD Next: восстановление доступа"
    public_url = os.environ.get('SUDNEXT_PUBLIC_URL','http://127.0.0.1:8092').rstrip('/')
    message.set_content(
        "Вы запросили восстановление доступа в SUD Next.\n\n"
        "Установите новый пароль по одноразовой ссылке (действует 30 минут):\n"
        +public_url+"/#reset="+token+
        "\n\nЕсли вы не запрашивали восстановление, проигнорируйте это письмо. "
        "Ваш пароль не изменится. Не передавайте ссылку другим людям.\n"
        "После установки нового пароля прежние сеансы будут закрыты.")
    try:
        with smtplib.SMTP_SSL(os.environ["SUDNEXT_SMTP_HOST"],465,timeout=15,context=ssl.create_default_context()) as mail:
            mail.login(os.environ["SUDNEXT_SMTP_USER"],os.environ["SUDNEXT_SMTP_PASSWORD"])
            mail.send_message(message)
        return True
    except (OSError,smtplib.SMTPException):
        # Do not leave a failed delivery token usable or remove a newer request.
        with storage.database() as db:
            db.execute('DELETE FROM account_resets WHERE token=?',(digest(token),))
        import logging
        logging.getLogger(__name__).warning("SUD Next SMTP recovery delivery failed")
        return False


@router.post("/password/forgot",status_code=202)
def forgot(request: Request,body: Recovery,background: BackgroundTasks):
    limit("forgot-ip:"+request.client.host,15)
    limit("forgot:"+digest(body.email.lower()),5,3600)
    if not all(os.environ.get("SUDNEXT_SMTP_"+k) for k in ("HOST","USER","PASSWORD")):
        raise HTTPException(503,"Почта не настроена. Обратитесь к администратору за ссылкой сброса.")
    background.add_task(mail_reset,body.email.lower())
    return {"message":"Если адрес зарегистрирован, на него придёт ссылка."}


@router.post("/password/reset")
def reset(request: Request,body: Reset):
    limit("reset:"+request.client.host,25)
    stored = password_hash(body.password)
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT r.username FROM account_resets AS r JOIN accounts AS a
                          ON a.username=r.username WHERE r.token=? AND r.expires>? AND a.disabled=0""",
                         (digest(body.token),time.time())).fetchone()
        if not row:
            raise HTTPException(400,"Ссылка недействительна или истекла.")
        set_password(db,row["username"],stored)
    return {"ok":True}


@router.get("/admin/users")
def users(request: Request):
    require_admin(request)
    with storage.database() as db:
        return [dict(row) for row in db.execute("""SELECT a.username,a.email,a.admin,a.disabled,a.reset_required,a.deletion_pending,
            (SELECT count(*) FROM studies s WHERE s.owner=a.username) AS study_count
            FROM accounts a ORDER BY a.username""")]


@router.post("/admin/users",status_code=201)
def create_user(request: Request,body: Registration):
    require_admin(request)
    add_account(body.username,body.email,body.password)
    return {"ok":True}


@router.patch("/admin/users/{username}/email")
def change_email(request: Request,username: str,body: EmailChange):
    require_admin(request)
    try:
        with storage.database() as db:
            if not db.execute("UPDATE accounts SET email=? WHERE username=?", (body.email.lower(),username)).rowcount:
                raise HTTPException(404,"Пользователь не найден.")
            db.execute("DELETE FROM account_resets WHERE username=?", (username,))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409,"Email уже используется.") from exc
    return {"ok":True}


@router.post("/admin/users/{username}/reset-password")
def admin_reset(request: Request,username: str):
    require_admin(request)
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("UPDATE accounts SET reset_required=1 WHERE username=? AND admin=0 AND disabled=0",
                             (username,)).rowcount
        if not changed:
            raise HTTPException(404,"Активный пользователь не найден.")
        db.execute("DELETE FROM account_sessions WHERE username=?", (username,))
        token = issue_reset(db,username)
    return {"reset_path":"/#reset="+token}


@router.delete("/admin/users/{username}")
def permanently_delete_user(request: Request,username: str):
    require_admin(request)
    if request.headers.get('x-confirm-delete') != username:
        raise HTTPException(400,'Подтвердите полное удаление: укажите логин в X-Confirm-Delete.')
    from .lifecycle import delete_user
    return delete_user(username)


@router.post('/desktop/session')
def desktop_session(request:Request,response:Response):
    """Ephemeral native launcher capability; disabled in normal web deployments."""
    expected = os.environ.get('SUDNEXT_DESKTOP_TOKEN','')
    supplied = request.headers.get('x-desktop-token','')
    if not expected or not secrets.compare_digest(expected,supplied):
        raise HTTPException(404,'Недоступно')
    with storage.database() as db:
        row = db.execute("SELECT username FROM accounts WHERE username='desktop'").fetchone()
    if row is None:
        add_account('desktop',None,secrets.token_urlsafe(32),admin=True)
    token = secrets.token_urlsafe(32)
    with storage.database() as db:
        db.execute("INSERT INTO account_sessions VALUES(?,?,?)",(digest(token),'desktop',time.time()+43200))
    response.set_cookie(COOKIE,token,max_age=43200,httponly=True,samesite='strict')
    return {'username':'desktop','admin':True}


if __name__ == "__main__":
    storage.initialize()
    initialize()
    password = getpass("New SUD Next admin password (12+ chars): ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords differ")
    add_account("admin",None,password,admin=True)
    with storage.database() as db:
        db.execute("UPDATE studies SET owner='admin' WHERE owner IS NULL")
    print("SUD Next administrator created.")
