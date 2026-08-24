import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from passlib.hash import argon2

from app.db import db_session

SESSION_COOKIE_NAME = "tvtracker_session"
SESSION_MAX_AGE_SECONDS = 30 * 24 * 60 * 60  # 30 days


def _get_setting(conn, key: str):
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set_setting(conn, key: str, value: str):
    conn.execute(
        "INSERT INTO setting (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_secret_key() -> str:
    with db_session() as conn:
        key = _get_setting(conn, "session_secret_key")
        if key is None:
            key = secrets.token_hex(32)
            _set_setting(conn, "session_secret_key", key)
        return key


def is_pin_set() -> bool:
    with db_session() as conn:
        return _get_setting(conn, "pin_hash") is not None


def set_pin(pin: str):
    with db_session() as conn:
        _set_setting(conn, "pin_hash", argon2.hash(pin))


def verify_pin(pin: str) -> bool:
    with db_session() as conn:
        stored = _get_setting(conn, "pin_hash")
        if stored is None:
            return False
        return argon2.verify(pin, stored)


def create_session_token() -> str:
    serializer = URLSafeTimedSerializer(get_secret_key())
    return serializer.dumps({"authenticated": True})


def verify_session_token(token: str) -> bool:
    serializer = URLSafeTimedSerializer(get_secret_key())
    try:
        data = serializer.loads(token, max_age=SESSION_MAX_AGE_SECONDS)
        return bool(data.get("authenticated"))
    except (BadSignature, SignatureExpired):
        return False
