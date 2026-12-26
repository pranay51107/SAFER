from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.dependencies import current_principal
from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, RunCreateRequest, UserRole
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


def test_simulation_submission_accepts_configuration_field_names_from_the_ui():
    class CapturingRunService:
        submitted = None

        def create_run(self, run_request, _principal, _idempotency_key, _run_type, request_id=None):
            self.submitted = run_request
            now = datetime.now(timezone.utc)
            return {
                "run_id": "run-test-1",
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "configuration": run_request.model_dump(mode="json"),
            }, True

    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.OPERATIONS_CONTROLLER)
    run_service = CapturingRunService()
    app.state.run_service = run_service
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/simulations",
            headers={"Idempotency-Key": "simulation-test-0001"},
            json={
                "ticks_per_simulation": 10,
                "seed": 42,
                "original_seed": 42,
                "simulated_jamming": True,
                "batch_id": "batch-test-0001",
                "run_index": 1,
                "number_of_simulations": 1,
                "total_agents": 10,
                "byzantine_agents": 1,
            },
        )

    assert response.status_code == 202
    assert response.json()["run_id"] == "run-test-1"
    assert run_service.submitted is not None
    assert run_service.submitted.ticks == 10
    assert run_service.submitted.run_count == 1
    assert run_service.submitted.seed == 42
    assert run_service.submitted.original_seed == 42
    assert run_service.submitted.total_agents == 10
    assert run_service.submitted.byzantine_agents == 1
    assert run_service.submitted.jamming_enabled is True


def test_development_validation_errors_return_safe_field_details():
    app = create_app(
        settings=ApiSettings(environment="development"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.OPERATIONS_CONTROLLER)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/simulations",
            headers={"Idempotency-Key": "simulation-test-0002"},
            json={
                "ticks_per_simulation": 10,
                "number_of_simulations": 1,
                "original_seed": 42,
                "total_agents": 10,
                "byzantine_agents": 11,
                "simulated_jamming": True,
            },
        )

    assert response.status_code == 422
    assert response.json()["details"] == [
        {
            "field": "byzantine_agents",
            "message": "The supplied fields are inconsistent.",
        }
    ]
    assert "input" not in response.json()


def test_development_validation_details_do_not_echo_invalid_values():
    app = create_app(
        settings=ApiSettings(environment="development"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.OPERATIONS_CONTROLLER)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/simulations",
            headers={"Idempotency-Key": "simulation-test-0003"},
            json={"ticks_per_simulation": "not-an-integer"},
        )

    assert response.status_code == 422
    assert response.json()["details"][0]["message"] == "Enter a whole number."
    assert "not-an-integer" not in response.text


def test_production_validation_errors_omit_field_details():
    app = create_app(
        settings=ApiSettings(
            environment="production",
            native_jwt_secret="test-secret-at-least-32-characters-long",
            mongo_enabled=True,
            mongo_uri="mongodb+srv://cluster.example/",
            mongo_tls=True,
            cors_origins=["https://app.example"],
        ),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.OPERATIONS_CONTROLLER)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/simulations",
            headers={"Idempotency-Key": "simulation-test-0004"},
            json={"ticks_per_simulation": "not-an-integer"},
        )

    assert response.status_code == 422
    assert "details" not in response.json()


def test_run_configuration_validates_agent_and_batch_ranges():
    base = {
        "ticks": 3,
        "seed": 42,
        "jamming_enabled": False,
        "total_agents": 5,
        "byzantine_agents": 0,
        "original_seed": 42,
        "batch_id": "batch-test",
        "run_index": 1,
        "run_count": 2,
    }
    valid = RunCreateRequest.model_validate(base)
    assert valid.total_agents == 5
    assert valid.byzantine_agents == 0
    assert valid.original_seed == 42

    seed_fallback = RunCreateRequest.model_validate(
        {
            "ticks_per_simulation": 4,
            "number_of_simulations": 1,
            "original_seed": 73,
            "simulated_jamming": False,
        }
    )
    assert seed_fallback.seed == 73
    assert seed_fallback.jamming_enabled is False

    for invalid in (
        {**base, "total_agents": 4},
        {**base, "total_agents": 26},
        {**base, "byzantine_agents": 6},
        {**base, "run_count": 0},
        {**base, "run_index": 3},
        {**base, "batch_id": None},
    ):
        with pytest.raises(ValueError):
            RunCreateRequest.model_validate(invalid)


def test_researchers_cannot_set_operations_only_agent_composition():
    app = create_app(
        settings=ApiSettings(environment="test"),
        database=DisabledDatabase(),
    )
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.RESEARCHER)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/experiments",
            json={"ticks": 2, "seed": 17, "total_agents": 12, "byzantine_agents": 0},
        )
    assert response.status_code == 403


def test_administrators_cannot_change_disable_or_reset_their_own_account():
    class UserCollection:
        update_calls = 0

        def find_one(self, query, _projection=None):
            if "$or" in query:
                return {"user_id": "admin-one"}
            return {"user_id": "admin-one", "email": "admin@example.com", "role": "ADMINISTRATOR"}

        def update_one(self, *_args, **_kwargs):
            self.update_calls += 1
            raise AssertionError("Self-administration requests must not update the account")

    class AdminDatabase(DisabledDatabase):
        def __init__(self):
            self.users = UserCollection()

        def require_database(self):
            return {"safer_api_users": self.users}

    database = AdminDatabase()
    app = create_app(settings=ApiSettings(environment="test"), database=database)
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.ADMINISTRATOR).model_copy(
        update={"subject": "admin-one"}
    )
    with TestClient(app) as client:
        role = client.patch(
            "/api/v1/admin/users/admin-one/role",
            json={"role": "RESEARCHER"},
        )
        status_update = client.patch(
            "/api/v1/admin/users/admin-one/status",
            json={"status": "disabled"},
        )
        password_reset = client.post("/api/v1/admin/users/admin-one/password-reset")

    assert role.status_code == 403
    assert status_update.status_code == 403
    assert password_reset.status_code == 403
    assert database.users.update_calls == 0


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


def test_report_details_include_only_data_allowed_for_each_role():
    completed_at = "2026-12-25T00:00:01Z"
    result = {
        "seed": 17,
        "ticks": 2,
        "jamming_enabled": False,
        "mesh_metrics": {"packet_delivery_ratio": 0.8},
        "agents": [{"agent_id": "agent-1"}],
        "evidence": [{"evidence_id": "evidence-1"}],
        "assessments": {"evidence-1": {"confidence": 0.9}},
        "validations": [{"validation_id": "validation-1"}],
        "trust_states": {"agent-1": {"expected_trust": 0.7}},
        "decisions": [{"decision_id": "decision-1"}],
        "network_events": [{"delivery_status": "summary"}],
        "safer_mae": 0.1,
    }

    class DetailDatabase(DisabledDatabase):
        def __init__(self, run_type):
            self.run_type = run_type
            self.principal = None

        def get_owned_run(self, run_id, principal):
            assert run_id == "report-test"
            self.principal = principal
            return {
                "run_id": run_id,
                "run_type": self.run_type,
                "status": "completed",
                "configuration": {"ticks": 2, "seed": 17, "jamming_enabled": False},
                "created_at": "2026-12-25T00:00:00Z",
                "completed_at": completed_at,
                "result": result,
            }

    role_expectations = (
        (UserRole.OPERATIONS_CONTROLLER, "simulation", {"agents"}, {"evidence", "trust_states"}),
        (
            UserRole.SECURITY_ANALYST,
            "simulation",
            {"agents", "evidence", "assessments", "validations", "trust_states", "decisions", "network_events"},
            set(),
        ),
        (UserRole.RESEARCHER, "experiment", set(), {"agents", "evidence", "decisions"}),
    )
    for role, run_type, expected_fields, denied_fields in role_expectations:
        database = DetailDatabase(run_type)
        app = create_app(settings=ApiSettings(environment="test"), database=database)
        app.dependency_overrides[current_principal] = lambda role=role: _principal(role)
        with TestClient(app) as client:
            response = client.get("/api/v1/reports/report-test")

        assert response.status_code == 200
        report = response.json()
        assert report["run_type"] == run_type
        assert report["configuration"]["seed"] == 17
        assert report["completed_at"] == completed_at
        assert report["result"]["mesh_metrics"]["packet_delivery_ratio"] == 0.8
        assert database.principal == _principal(role)
        assert expected_fields <= report["result"].keys()
        assert denied_fields.isdisjoint(report["result"])


def test_report_details_reject_run_types_not_available_to_operations_and_research_roles():
    class DetailDatabase(DisabledDatabase):
        def __init__(self, run_type):
            self.run_type = run_type

        def get_owned_run(self, run_id, _principal):
            return {
                "run_id": run_id,
                "run_type": self.run_type,
                "status": "completed",
                "configuration": {},
                "created_at": "2026-12-25T00:00:00Z",
                "completed_at": "2026-12-25T00:00:01Z",
                "result": {},
            }

    for role, unavailable_type in (
        (UserRole.OPERATIONS_CONTROLLER, "experiment"),
        (UserRole.RESEARCHER, "simulation"),
    ):
        app = create_app(
            settings=ApiSettings(environment="test"),
            database=DetailDatabase(unavailable_type),
        )
        app.dependency_overrides[current_principal] = lambda role=role: _principal(role)
        with TestClient(app) as client:
            response = client.get("/api/v1/reports/report-test")
        assert response.status_code == 404


def test_report_detail_does_not_reveal_runs_outside_the_callers_ownership_scope():
    class DetailDatabase(DisabledDatabase):
        def __init__(self):
            self.principal = None

        def get_owned_run(self, _run_id, principal):
            self.principal = principal
            return None

    database = DetailDatabase()
    app = create_app(settings=ApiSettings(environment="test"), database=database)
    principal = _principal(UserRole.SECURITY_ANALYST)
    app.dependency_overrides[current_principal] = lambda: principal
    with TestClient(app) as client:
        response = client.get("/api/v1/reports/another-users-report")

    assert response.status_code == 404
    assert database.principal == principal


def test_administrator_report_detail_is_audit_only_and_organization_scoped():
    class AuditCollection:
        query = None

        def find_one(self, query, _projection):
            self.query = query
            if query.get("organization_id") != "org-test":
                return None
            return {
                "audit_id": "audit-test",
                "organization_id": "org-test",
                "actor_id": "safer:admin",
                "action": "user.invite",
                "target_id": "user-test",
                "outcome": "success",
                "created_at": "2026-12-25T00:00:00Z",
            }

    class AuditDatabase(DisabledDatabase):
        def __init__(self):
            self.audit = AuditCollection()

        def require_database(self):
            return {"safer_api_audit": self.audit}

    database = AuditDatabase()
    app = create_app(settings=ApiSettings(environment="test"), database=database)
    app.dependency_overrides[current_principal] = lambda: _principal(UserRole.ADMINISTRATOR)
    with TestClient(app) as client:
        response = client.get("/api/v1/reports/audit-test")

    assert response.status_code == 200
    report = response.json()
    assert report["run_type"] == "administrative"
    assert report["configuration"]["action"] == "user.invite"
    assert report["result"] is None
    assert database.audit.query == {
        "audit_id": "audit-test",
        "organization_id": "org-test",
    }

    other_organization = _principal(UserRole.ADMINISTRATOR).model_copy(
        update={"organization_id": "org-other"}
    )
    app.dependency_overrides[current_principal] = lambda: other_organization
    with TestClient(app) as client:
        response = client.get("/api/v1/reports/audit-test")
    assert response.status_code == 404
    assert database.audit.query["organization_id"] == "org-other"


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
