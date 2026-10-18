import os
from contextlib import contextmanager

import mysql.connector
from mysql.connector import pooling

_pool = None


def _config() -> dict:
    cfg = dict(
        host=os.environ["DB_HOST"],
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.getenv("DB_PASSWORD", ""),
        charset="utf8mb4",
        connection_timeout=15,
        time_zone=os.getenv("DB_TIMEZONE", "-05:00"),  # hora de Colombia
    )
    if os.getenv("DB_SSL", "true").strip().lower() in ("0", "false", "no"):
        cfg["ssl_disabled"] = True
    return cfg


def _get_pool():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(
            pool_name="tecno",
            pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
            **_config(),
        )
    return _pool


@contextmanager
def connection():
    conn = _get_pool().get_connection()
    try:
        conn.ping(reconnect=True, attempts=3, delay=1)
    except Exception:
        pass
    try:
        yield conn
    finally:
        conn.close()  # la devuelve al pool


def fetch_all(sql: str, params: tuple = ()) -> list[dict]:
    with connection() as conn:
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall()
            conn.commit()
            return rows
        finally:
            cur.close()


def fetch_one(sql: str, params: tuple = ()) -> dict | None:
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> int:
    """INSERT/UPDATE/DELETE: confirma el cambio y devuelve el último id."""
    with connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(sql, params)
            conn.commit()
            return cur.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()


@contextmanager
def transaction():
    """Todo o nada: si algo falla dentro del `with`, se deshace TODO."""
    with connection() as conn:
        cur = conn.cursor(dictionary=True)
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()