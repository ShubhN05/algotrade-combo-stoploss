"""The 6-digit phone code (TOTP, RFC 6238), as used by authenticator apps."""
import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

PERIOD = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def step_at(now: float) -> int:
    return int(now // PERIOD)


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def match(secret: str, code: str, now: float, after_step: int):
    """The time step the code belongs to, or None. A step can be used only once.

    One step either side is allowed for small clock differences.
    """
    if not (len(code) == DIGITS and code.isascii() and code.isdigit()):
        return None
    current = step_at(now)
    for step in (current - 1, current, current + 1):
        if step > after_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def grouped(secret: str) -> str:
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))


def uri(secret: str, name: str) -> str:
    return f"otpauth://totp/AlgoTrade:{quote(name)}?secret={secret}&issuer=AlgoTrade"
