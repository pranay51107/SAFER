from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException

from backend.api.auth import verify_access_token
from backend.api.native_auth import (
    create_access_token,
    hash_password,
    validate_password,
    verify_password,
)
from backend.api.routes import _authorized_result, _has_valid_performance_metrics
from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, UserRole
from backend.api.settings import ApiSettings


class StubJwksClient:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token: str):
        return SimpleNamespace(key=self.key)


def test_verified_native_access_token_requires_issuer_and_audience():
    settings = ApiSettings(native_jwt_secret="test-secret-at-least-32-characters-long")
    token, _expires_in = create_access_token("safer:test-user", settings)
    claims = verify_access_token(token, settings)
    assert claims["sub"] == "safer:test-user"

    with pytest.raises(HTTPException) as error:
        wrong_audience = jwt.encode(
            {
                "sub": "safer:test-user",
                "jti": "test-jti",
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                "iss": "safer-native",
                "aud": "other-api",
            },
            settings.native_jwt_secret,
            algorithm="HS256",
        )
        verify_access_token(wrong_audience, settings)
    assert error.value.status_code == 401

    with pytest.raises(HTTPException) as issuer_error:
        wrong_issuer = jwt.encode(
            {
                "sub": "safer:test-user",
                "jti": "test-jti",
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                "iss": "attacker",
                "aud": "safer-api",
            },
            settings.native_jwt_secret,
            algorithm="HS256",
        )
        verify_access_token(wrong_issuer, settings)
    assert issuer_error.value.status_code == 401

    expired = jwt.encode(
        {
            "sub": "safer:test-user",
            "jti": "expired-jti",
            "iat": datetime.now(timezone.utc) - timedelta(minutes=10),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
            "iss": "safer-native",
            "aud": "safer-api",
        },
        settings.native_jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as expiry_error:
        verify_access_token(expired, settings)
    assert expiry_error.value.status_code == 401


def test_native_validation_is_unavailable_without_jwt_configuration():
    with pytest.raises(HTTPException) as error:
        verify_access_token("not-a-token", ApiSettings())
    assert error.value.status_code == 503


def test_verified_access_token_rejects_missing_subject():
    settings = ApiSettings(native_jwt_secret="test-secret-at-least-32-characters-long")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "jti": "test-jti",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": "safer-native",
            "aud": "safer-api",
        },
        settings.native_jwt_secret,
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as error:
        verify_access_token(token, settings)

    assert error.value.status_code == 401


def test_administrator_role_does_not_grant_operational_or_evidence_access():
    permissions = ROLE_PERMISSIONS[UserRole.ADMINISTRATOR]
    assert "admin:users:manage" in permissions
    assert "evidence:read" not in permissions
    assert "simulations:run" not in permissions


def test_argon2_password_hash_is_verified_not_stored_plaintext():
    password = "A-strong-test-password"
    password_hash = hash_password(password)
    assert password_hash != password
    assert password_hash.startswith("$argon2")
    assert verify_password(password, password_hash) is True
    assert verify_password("wrong-password", password_hash) is False
    with pytest.raises(HTTPException) as error:
        validate_password("short")
    assert error.value.status_code == 422


def test_reset_tokens_are_hashed_and_distinct():
    from backend.api.native_auth import generate_reset_token, reset_token_hash

    token = generate_reset_token()
    digest = reset_token_hash(token)
    assert token != digest
    assert len(token) >= 32
    assert len(digest) == 64
    assert reset_token_hash(token) == digest


def test_role_permission_sets_are_distinct():
    operations = ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER]
    analyst = ROLE_PERMISSIONS[UserRole.SECURITY_ANALYST]
    research = ROLE_PERMISSIONS[UserRole.RESEARCHER]
    administrator = ROLE_PERMISSIONS[UserRole.ADMINISTRATOR]

    assert "simulations:run" in operations
    assert "evidence:read" not in operations
    assert "trust:read" in analyst
    assert "evidence:read" in analyst
    assert "experiments:run" in research
    assert "simulations:run" not in research
    assert "admin:users:manage" in administrator
    assert "dashboard:read" not in administrator


def test_result_projection_enforces_role_permissions():
    result = {
        "safer_mae": 1.0,
        "mesh_metrics": {"packet_delivery_ratio": 0.8},
        "trust_states": {"A1": {"expected_trust": 0.7}},
        "evidence": [{"id": "ev1"}],
        "decisions": [{"decision_id": "d1"}],
    }
    def principal(role):
        return ApiPrincipal(
            subject="auth0|user",
            email="user@example.com",
            role=role,
            organization_id="org-one",
            permissions=ROLE_PERMISSIONS[role],
        )

    operations = _authorized_result(result, principal(UserRole.OPERATIONS_CONTROLLER))
    research = _authorized_result(result, principal(UserRole.RESEARCHER))
    analyst = _authorized_result(result, principal(UserRole.SECURITY_ANALYST))

    assert "evidence" not in operations
    assert "trust_states" not in operations
    assert "evidence" not in research
    assert "decisions" not in research
    assert "evidence" in analyst
    assert "decisions" in analyst


def test_performance_metrics_are_unavailable_without_a_finite_error_measure():
    assert _has_valid_performance_metrics(None) is False
    assert _has_valid_performance_metrics({"safer_mae": None, "safer_rmse": None}) is False
    assert _has_valid_performance_metrics({"safer_mae": float("nan")}) is False
    assert _has_valid_performance_metrics({"safer_mae": 0.0}) is True


def test_production_settings_reject_wildcard_cors_and_missing_native_secret():
    with pytest.raises(ValueError):
        ApiSettings(
            environment="production",
            auth0_domain="tenant.example",
            auth0_audience="safer-api",
            mongo_enabled=True,
            mongo_uri="mongodb+srv://cluster.example/",
            cors_origins=["*"],
        )
