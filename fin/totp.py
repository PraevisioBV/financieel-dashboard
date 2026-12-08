"""Time-based one-time codes (TOTP, RFC 6238) for two-step login, standard library only.
Copied from AmbuMetric (ambumetric/totp.py at 5a7f07c); only the issuer name differs.

Works with every authenticator app (Microsoft Authenticator, Google Authenticator, ...): 6 digits, 30 seconds, SHA-1.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote

STAP = 30
ISSUER = "Praevisio Financieel"  # name the authenticator app shows next to the code


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()  # 160 bits, 32 characters


def _code(secret: str, counter: int) -> str:
    h = hmac.new(base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def verify(secret: str, code, last_counter: int | None = None, window: int = 1, now: float | None = None) -> int | None:
    """Returns the time step of a valid code, or None. A code (or an older one) can never be used twice:
    steps up to last_counter are refused."""
    code = re.sub(r"\s", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", code):
        return None
    t = int((time.time() if now is None else now) // STAP)
    for c in range(t - window, t + window + 1):
        if last_counter is not None and c <= last_counter:
            continue
        if hmac.compare_digest(_code(secret, c), code):
            return c
    return None


def uri(secret: str, email: str) -> str:
    return f"otpauth://totp/{quote(ISSUER)}:{quote(email)}?secret={secret}&issuer={quote(ISSUER)}&digits=6&period={STAP}"


def groepen(secret: str) -> str:
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
