from base64 import b64decode
from secrets import token_bytes

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.integrations.github import Unavailable


def cipher(settings):
    key = settings.integration_encryption_key
    try:
        raw = b64decode(key.get_secret_value(), altchars=b"-_", validate=True) if key else b""
    except ValueError:
        raw = b""
    if len(raw) != 32:
        raise Unavailable("integration_unconfigured")
    return AESGCM(raw)


def seal(settings, context, data):
    nonce = token_bytes(12)
    return nonce + cipher(settings).encrypt(nonce, data.encode(), context.encode())


def unseal(settings, context, protected):
    try:
        return cipher(settings).decrypt(protected[:12], protected[12:], context.encode()).decode()
    except (InvalidTag, UnicodeError, ValueError):
        raise Unavailable("reconnect_required") from None
