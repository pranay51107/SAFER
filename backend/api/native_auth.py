from __future__ import annotations

import hashlib
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, status
from jwt.exceptions import InvalidTokenError

from backend.api.settings import ApiSettings


password_hasher = PasswordHasher()
_revoked_jtis: dict[str, float] = {}
_login_failures: dict[str, list[float]] = {}
_forgot_failures: dict[str, list[float]] = {}
_auth_lock = threading.Lock()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def validate_password(password: str) -> None:
    if len(password) < 12:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must contain at least 12 characters",
        )
    if password != password.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must not have leading or trailing whitespace",
        )


def create_access_token(subject: str, settings: ApiSettings) -> tuple[str, int]:
    if not settings.native_jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Native authentication is not configured",
        )
    expires_in = settings.native_access_token_minutes * 60
    now = datetime.now(timezone.utc)
    claims = {
        "sub": subject,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "iss": "safer-native",
        "aud": "safer-api",
    }
    token = jwt.encode(claims, settings.native_jwt_secret, algorithm="HS256")
    return token, expires_in


def verify_access_token(
    token: str,
    settings: ApiSettings,
) -> dict[str, Any]:
    if not settings.native_jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Native authentication is not configured",
        )
    try:
        claims = jwt.decode(
            token,
            settings.native_jwt_secret,
            algorithms=["HS256"],
            audience="safer-api",
            issuer="safer-native",
            options={"require": ["exp", "iat", "sub", "jti"]},
            leeway=5,
        )
        jti = claims.get("jti")
        subject = claims.get("sub")
        if not isinstance(jti, str) or not jti:
            raise InvalidTokenError("Missing JWT identifier")
        if not isinstance(subject, str) or not subject:
            raise InvalidTokenError("Missing subject")
        with _auth_lock:
            if jti in _revoked_jtis:
                raise InvalidTokenError("Token revoked")
        return claims
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def revoke_token(claims: dict[str, Any], settings: ApiSettings) -> None:
    jti = claims["jti"]
    exp = claims["exp"]
    expires_at = float(exp) if isinstance(exp, (int, float)) else time.time()
    with _auth_lock:
        _revoked_jtis[jti] = expires_at
        for revoked_jti, revoked_exp in list(_revoked_jtis.items()):
            if revoked_exp <= time.time():
                _revoked_jtis.pop(revoked_jti, None)


def check_login_limited(email: str, settings: ApiSettings) -> None:
    key = email.strip().lower()
    cutoff = time.time() - settings.login_lockout_minutes * 60
    with _auth_lock:
        attempts = [attempt for attempt in _login_failures.get(key, []) if attempt >= cutoff]
        _login_failures[key] = attempts
        if len(attempts) >= settings.login_max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts",
            )


def record_login_failure(email: str) -> None:
    key = email.strip().lower()
    with _auth_lock:
        _login_failures.setdefault(key, []).append(time.time())


def clear_login_failures(email: str) -> None:
    key = email.strip().lower()
    with _auth_lock:
        _login_failures.pop(key, None)


def generate_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def generate_reset_token() -> str:
    return secrets.token_urlsafe(48)


def invitation_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_forgot_limited(email: str, settings: ApiSettings) -> None:
    key = email.strip().lower()
    cutoff = time.time() - settings.login_lockout_minutes * 60
    with _auth_lock:
        attempts = [attempt for attempt in _forgot_failures.get(key, []) if attempt >= cutoff]
        _forgot_failures[key] = attempts
        if len(attempts) >= settings.login_max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many recovery requests",
            )


def record_forgot_request(email: str) -> None:
    key = email.strip().lower()
    with _auth_lock:
        _forgot_failures.setdefault(key, []).append(time.time())

