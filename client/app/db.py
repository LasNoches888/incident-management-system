"""Подключение к PostgreSQL и выполнение запросов от имени роли пользователя.

Клиент подключается служебной учётной записью `incident_app`, проверяет логин и пароль
функцией `fn_authenticate()` и переключается в роль `app_observer/app_engineer/app_admin/app_head`
через `SET ROLE`. Поэтому все дальнейшие запросы выполняются с правами вошедшего пользователя,
а запреты проверяет СУБД, а не интерфейс.
"""
import time
from dataclasses import dataclass

import psycopg
from psycopg import sql

ROLE_DB = {"head": "app_head", "admin": "app_admin", "engineer": "app_engineer", "observer": "app_observer"}


class AuthError(Exception):
    pass


@dataclass
class User:
    user_id: int
    full_name: str
    role: str


def error_text(exc: Exception) -> str:
    """Короткое сообщение об ошибке без служебного CONTEXT из PL/pgSQL."""
    diag = getattr(exc, "diag", None)
    if diag is not None and getattr(diag, "message_primary", None):
        return diag.message_primary
    return str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__


class Database:
    def __init__(self):
        self.conn = None
        self.user = None
        self.host = ""
        self.dbname = ""

    # ---- подключение и вход -------------------------------------------------
    def connect(self, host, port, dbname, user, password, timeout=8):
        self.conn = psycopg.connect(host=host, port=int(port), dbname=dbname, user=user,
                                    password=password, connect_timeout=timeout, autocommit=True)
        self.host, self.dbname = f"{host}:{port}", dbname

    def login(self, login: str, password: str) -> User:
        rows = self.fetch("SELECT user_id, full_name, role FROM fn_authenticate(%s, %s)", (login, password))
        if not rows:
            raise AuthError("Неверный логин или пароль, либо учётная запись заблокирована")
        user = User(int(rows[0][0]), rows[0][1], rows[0][2])
        with self.conn.cursor() as cur:
            cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(ROLE_DB[user.role])))
        self.user = user
        return user

    def close(self):
        try:
            if self.conn is not None:
                self.conn.close()
        finally:
            self.conn = None

    # ---- запросы --------------------------------------------------------------
    def fetch(self, query, params=None):
        with self.conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else []

    def query(self, query, params=None):
        """-> (список имён столбцов, список строк)"""
        with self.conn.cursor() as cur:
            cur.execute(query, params)
            if not cur.description:
                return [], []
            return [d.name for d in cur.description], cur.fetchall()

    def call(self, query, params=None):
        """Вызов хранимой процедуры: возвращает первое значение результата (или None)."""
        rows = self.fetch(query, params)
        return rows[0][0] if rows else None

    def readonly_query(self, query, limit=1000):
        """Запрос из SQL-консоли: транзакция только для чтения, один оператор, ограничение времени и строк."""
        started = time.perf_counter()
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '10s'")
                cur.execute(query, prepare=True)          # расширенный протокол: несколько команд в одном запросе запрещены
                if not cur.description:
                    return [], [], time.perf_counter() - started, False
                cols = [d.name for d in cur.description]
                rows = cur.fetchmany(limit + 1)
        truncated = len(rows) > limit
        return cols, rows[:limit], time.perf_counter() - started, truncated
