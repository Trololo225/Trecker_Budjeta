"""Пароли и контроль целостности файлов (ЛР 19, 23)."""
import hashlib
import hmac
import os

ITERATIONS = 120_000


def hash_password(password, salt=None):
    """PBKDF2-HMAC-SHA256 с солью (улучшение слабого места из ЛР 23 и 33)."""
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    """Проверяет пароль по сохранённому значению; на мусор отвечает False."""
    try:
        _, iterations, salt_hex, hash_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


def file_hash(path):
    """SHA-256 файла (ЛР 23)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
