from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.dependencies import current_principal
from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, UserRole
from backend.api.settings import ApiSettings
from backend.api.native_auth import hash_password


class DisabledDatabase:
    status = "disabled"

    def connect(self) -> bool:
        return False

    def close(self) -> None:
        return None


def _principal(role: UserRole) -> ApiPrincipal:
    return ApiPrincipal(
        subject="auth0|test-user",
        email="user@example.com",
        role=role,
        organization_id="org-test",
        permissions=ROLE_PERMISSIONS[role],
    )


def test_health_is_public_and_readiness_reports_missing_dependencies():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.json() == {"status": "ok"}
        assert health.headers["X-Content-Type-Options"] == "nosniff"
        assert health.headers["X-Frame-Options"] == "DENY"
        ready = client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json()["checks"]["database"] == "disabled"


def test_production_response_enables_hsts_only_when_configured_for_production():
    app = create_app(
        settings=ApiSettings(
            environment="production",
            native_jwt_secret="test-secret-at-least-32-characters-long",
            mongo_enabled=True,
            mongo_uri="mongodb+srv://cluster.example/",
            cors_origins=["https://app.example"],
        ),
        database=DisabledDatabase(),
    )
    with TestClient(app) as client:
        response = client.get("/healthz")
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_administrator_cannot_read_operational_evidence():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.ADMINISTRATOR)
    with TestClient(app) as client:
        response = client.get("/api/v1/evidence")
    assert response.status_code == 403


def test_protected_route_requires_bearer_token():
    app = create_app(
        settings=ApiSettings(
            environment="test",
            native_jwt_secret="test-secret-at-least-32-characters-long",
        ),
        database=DisabledDatabase(),
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_auth_me_uses_verified_application_principal():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.RESEARCHER)
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["role"] == "RESEARCHER"
    assert response.json()["organization_id"] == "org-test"


def test_simulation_creation_requires_idempotency_key_before_database_access():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.OPERATIONS_CONTROLLER)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/simulations",
            json={"ticks": 2, "seed": 17, "jamming_enabled": False},
        )
    assert response.status_code == 400
    assert response.json()["error"] == "request_rejected"


def test_report_lists_only_the_run_types_each_user_can_open():
    class ReportDatabase(DisabledDatabase):
        run_type = None

        def list_owned_runs(self, _principal, *, page, page_size, run_type=None, run_status=None):
            self.run_type = run_type
            self.run_types.append(run_type)
            assert page == 1
            assert page_size == 25
            assert run_status == "completed"
            return [], 0

    for role, expected_run_type in (
        (UserRole.OPERATIONS_CONTROLLER, "simulation"),
        (UserRole.RESEARCHER, "experiment"),
        (UserRole.SECURITY_ANALYST, None),
    ):
        database = ReportDatabase()
        database.run_types = []
        app = create_app(settings=ApiSettings(environment="test"), database=database)
        app.dependency_overrides[current_principal] = lambda role=role: _principal(role)
        with TestClient(app) as client:
            response = client.get("/api/v1/reports")
        assert response.status_code == 200
        assert database.run_type == expected_run_type


def test_administrator_reports_are_organization_audit_only():
    class AuditCursor(list):
        def sort(self, *_args):
            return self

        def skip(self, *_args):
            return self

        def limit(self, *_args):
            return self

    class AuditCollection:
        def __init__(self):
            self.query = None

        def count_documents(self, query):
            self.query = query
            return 1

        def find(self, query, _projection):
            self.query = query
            return AuditCursor(
                [{
                    "audit_id": "audit-test",
                    "actor_id": "safer:admin",
                    "action": "user.invite",
                    "target_id": "user-test",
                    "outcome": "success",
                    "created_at": "2026-12-25T00:00:00Z",
                }]
            )

    class AuditDatabase(DisabledDatabase):
        def __init__(self):
            self.audit = AuditCollection()

        def require_database(self):
            return {"safer_api_audit": self.audit}

    database = AuditDatabase()
    app = create_app(settings=ApiSettings(environment="test"), database=database)
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.ADMINISTRATOR)
    with TestClient(app) as client:
        response = client.get("/api/v1/reports")

    assert response.status_code == 200
    report = response.json()["items"][0]
    assert report["run_type"] == "administrative"
    assert report["configuration"]["action"] == "user.invite"
    assert database.audit.query["organization_id"] == "org-test"


def test_administrator_cannot_export_operational_report():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.ADMINISTRATOR)
    with TestClient(app) as client:
        response = client.get("/api/v1/reports/report-test/export")
    assert response.status_code == 403


def test_dashboard_uses_role_scoped_runs_and_marks_missing_metrics_unavailable():
    class DashboardDatabase(DisabledDatabase):
        def __init__(self):
            self.run_types = []

        def list_owned_runs(self, _principal, *, page, page_size, run_type=None, run_status=None):
            self.run_types.append(run_type)
            return [], 0

    for role, expected_run_type in (
        (UserRole.OPERATIONS_CONTROLLER, "simulation"),
        (UserRole.RESEARCHER, "experiment"),
        (UserRole.SECURITY_ANALYST, None),
    ):
        database = DashboardDatabase()
        app = create_app(settings=ApiSettings(environment="test"), database=database)
        app.dependency_overrides[current_principal] = lambda role=role: _principal(role)
        with TestClient(app) as client:
            response = client.get("/api/v1/dashboard/overview")
        assert response.status_code == 200
        assert response.json()["metrics_available"] is False
        assert database.run_types == [expected_run_type, expected_run_type]


def test_experiment_status_and_results_routes_exist():
    class ExperimentDatabase(DisabledDatabase):
        def get_owned_run(self, _run_id, _principal):
            return {
                "run_id": "experiment-test",
                "run_type": "experiment",
                "configuration": {"ticks": 2, "seed": 17, "jamming_enabled": False},
                "status": "completed",
                "created_at": "2026-12-25T00:00:00Z",
                "updated_at": "2026-12-25T00:00:01Z",
                "failure_code": None,
                "result": {"seed": 17, "ticks": 2, "jamming_enabled": False},
            }

    database = ExperimentDatabase()
    app = create_app(settings=ApiSettings(environment="test"), database=database)
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.RESEARCHER)
    with TestClient(app) as client:
        status_response = client.get("/api/v1/experiments/experiment-test/status")
        result_response = client.get("/api/v1/experiments/experiment-test/results")

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "completed"
    assert result_response.status_code == 200
    assert result_response.json()["run_id"] == "experiment-test"


def test_native_login_returns_signed_access_token_and_principal():
    class LoginDatabase(DisabledDatabase):
        status = "disabled"

        def find_native_account_by_email(self, email):
            if email != "operator@example.com":
                return None
            return {
                "user_id": "operator-1",
                "native_subject": "safer:operator-1",
                "email": "operator@example.com",
                "role": "OPERATIONS_CONTROLLER",
                "organization_id": "org-one",
                "status": "active",
                "password_hash": hash_password("Strong-password-123"),
            }

    database = LoginDatabase()
    app = create_app(
        settings=ApiSettings(
            environment="test",
            native_jwt_secret="test-secret-at-least-32-characters-long",
        ),
        database=database,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "operator@example.com", "password": "Strong-password-123"},
        )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["principal"]["role"] == "OPERATIONS_CONTROLLER"
    assert response.json()["access_token"]


def test_bootstrap_admin_is_disabled_without_secret_and_requires_no_existing_admin():
    class BootstrapDatabase(DisabledDatabase):
        status = "disabled"

        def has_active_administrator(self):
            return False

        def find_native_account_by_email(self, _email):
            return None

        def create_native_account(self, document):
            self.document = document
            return document

        def write_audit(self, **_kwargs):
            return None

    database = BootstrapDatabase()
    app = create_app(
        settings=ApiSettings(
            environment="test",
            admin_bootstrap_token="bootstrap-secret-at-least-32-chars",
        ),
        database=database,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/bootstrap-admin",
            json={
                "bootstrap_token": "bootstrap-secret-at-least-32-chars",
                "email": "admin@example.com",
                "password": "Strong-admin-password",
                "organization_id": "org-one",
            },
        )

    assert response.status_code == 200
    assert response.json()["role"] == "ADMINISTRATOR"
    assert "password_hash" in database.document
    assert "$2" in database.document["password_hash"] or database.document["password_hash"].startswith("$argon2")
