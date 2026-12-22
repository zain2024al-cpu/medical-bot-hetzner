"""التحقق من initData الذي يرسله تيليجرام مع كل طلب من الـ Mini App.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
secret = HMAC_SHA256(key="WebAppData", msg=bot_token)
hash   = HMAC_SHA256(key=secret, msg=data_check_string) بالـ hex
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE_SECONDS = 24 * 3600
KEY_PREFIX = "key:"
KEY_DAYS = 30


class AuthError(Exception):
    pass


def validate_init_data(init_data: str, bot_token: str, max_age: int = MAX_AGE_SECONDS,
                       now: float | None = None) -> dict:
    """يعيد بيانات المستخدم {id, first_name, ...} أو يرفع AuthError."""
    if not init_data or not bot_token:
        raise AuthError("missing init data")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received = pairs.pop("hash", None)
    if not received:
        raise AuthError("missing hash")
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise AuthError("bad signature")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError:
        raise AuthError("bad auth_date")
    if max_age and ((now or time.time()) - auth_date) > max_age:
        raise AuthError("expired")
    try:
        user = json.loads(pairs.get("user") or "{}")
    except ValueError:
        raise AuthError("bad user")
    if not isinstance(user, dict) or not user.get("id"):
        raise AuthError("no user")
    return user


# ── مفتاح زر لوحة المفاتيح ────────────────────────────────────────────────────
# تيليجرام يفتح الصفحة من زر لوحة المفاتيح بلا initData. فيحمل رابط الزر مفتاحاً
# نوقّعه نحن: المستخدم + تاريخ الانتهاء. الصلاحية نفسها (معتمد/مختبِر) تُفحص مع كل طلب.
def _key_sig(body: str, bot_token: str) -> str:
    secret = hmac.new(b"MiniAppCardKey", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()


def make_card_key(tg_id: int, bot_token: str, now: float | None = None) -> str:
    if not bot_token:
        raise AuthError("missing bot token")
    body = f"{int(tg_id)}.{int(now or time.time()) + KEY_DAYS * 86400}"
    return f"{body}.{_key_sig(body, bot_token)}"


def read_card_key(key: str, bot_token: str, now: float | None = None) -> int:
    body, _, sig = (key or "").rpartition(".")
    if not body or not bot_token or not hmac.compare_digest(
            _key_sig(body, bot_token).encode(), sig.encode()):
        raise AuthError("bad key")
    uid, _, expires = body.partition(".")
    if int(expires) < (now or time.time()):
        raise AuthError("expired")
    return int(uid)


def sign_for_tests(fields: dict, bot_token: str) -> str:
    """يبني initData موقَّعاً (للاختبارات فقط)."""
    from urllib.parse import urlencode
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})
