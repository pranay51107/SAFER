from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError

from backend.api.auth import verify_access_token

from backend.api.dependencies import current_principal, require_permission
from backend.api.native_auth import (
    check_login_limited,
    clear_login_failures,
    create_access_token,
    check_forgot_limited,
    generate_invitation_token,
    generate_reset_token,
    invitation_token_hash,
    record_login_failure,
    record_forgot_request,
    reset_token_hash,
    revoke_token,
    validate_password,
    verify_password,
    hash_password,
)
from backend.api.models import (
    AccountStatusRequest,
    ApiPrincipal,
    AuthMeResponse,
    BootstrapAdminRequest,
    DashboardOverviewResponse,
    ErrorResponse,
    InvitationRequest,
    InvitationResponse,
    LatestDecisionResponse,
    LoginRequest,
    LoginResponse,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    NetworkOverviewResponse,
    PageResponse,
    PermissionsResponse,
    RegisterRequest,
    RoleUpdateRequest,
    RunCreateRequest,
    RunResult,
    RunSummary,
    UserRole,
)
from backend.api.run_service import IdempotencyConflictError, RunQueueFullError

logger = logging.getLogger("safer.api.routes")
router = APIRouter(prefix="/api/v1")
IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def _check_page_size(request: Request, page_size: int) -> None:
    if page_size > request.app.state.settings.max_page_size:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"page_size must not exceed {request.app.state.settings.max_page_size}",
        )


def _page(items: list[dict[str, Any]], page: int, page_size: int, total: int, availability: str = "available") -> PageResponse:
    return PageResponse(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        availability=availability,
    )


def _result_items_with_run_context(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            **row["item"],
            "run_id": row["run_id"],
            "run_completed_at": row.get("completed_at"),
        }
        for row in rows
    ]


def _run_summary(run: dict[str, Any]) -> RunSummary:
    return RunSummary(
        run_id=run["run_id"],
        status=run["status"],
        created_at=run["created_at"],
        updated_at=run["updated_at"],
        configuration=RunCreateRequest.model_validate(run["configuration"]),
        progress=run.get("progress"),
        failure_code=run.get("failure_code"),
    )


def _visible_run_type(principal: ApiPrincipal) -> str | None:
    if principal.role is UserRole.OPERATIONS_CONTROLLER:
        return "simulation"
    if principal.role is UserRole.RESEARCHER:
        return "experiment"
    return None


def _has_valid_performance_metrics(result: dict[str, Any] | None) -> bool:
    if result is None:
        return False
    metric_names = (
        "safer_mae",
        "safer_rmse",
        "arithmetic_mean_mae",
        "arithmetic_mean_rmse",
    )
    return any(
        isinstance(result.get(name), (int, float))
        and not isinstance(result.get(name), bool)
        and math.isfinite(result[name])
        for name in metric_names
    )


def _require_run(request: Request, run_id: str, principal: ApiPrincipal) -> dict[str, Any]:
    run = request.app.state.database.get_owned_run(run_id, principal)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run


def _authorized_result(result: dict[str, Any] | None, principal: ApiPrincipal) -> dict[str, Any] | None:
    if result is None:
        return None
    fields = {
        "seed",
        "ticks",
        "jamming_enabled",
        "mesh_metrics",
        "safer_mae",
        "safer_rmse",
        "safer_valid_estimate_count",
        "arithmetic_mean_mae",
        "arithmetic_mean_rmse",
        "baseline_valid_estimate_count",
    }
    if "agents:read" in principal.permissions:
        fields.add("agents")
    if "trust:read" in principal.permissions:
        fields.add("trust_states")
    if "evidence:read" in principal.permissions:
        fields.update({"evidence", "assessments", "validations"})
    if "decisions:read" in principal.permissions:
        fields.add("decisions")
    if "network:read" in principal.permissions:
        fields.add("network_events")
    return {key: value for key, value in result.items() if key in fields}


def _create_run(
    request: Request,
    run_request: RunCreateRequest,
    principal: ApiPrincipal,
    idempotency_key: str | None,
    run_type: str,
) -> tuple[dict[str, Any], bool]:
    if not idempotency_key or not IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid Idempotency-Key header is required",
        )
    try:
        return request.app.state.run_service.create_run(
            run_request,
            principal,
            idempotency_key,
            run_type,
            request_id=getattr(request.state, "request_id", None),
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used with different run parameters",
        ) from exc
    except RunQueueFullError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Simulation queue is full",
            headers={"Retry-After": "5"},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Simulation persistence is unavailable",
        ) from exc


@router.get("/auth/me", response_model=AuthMeResponse)
def auth_me(principal: ApiPrincipal = Depends(current_principal)) -> AuthMeResponse:
    return AuthMeResponse(
        subject=principal.subject,
        email=principal.email,
        role=principal.role,
        organization_id=principal.organization_id,
    )


@router.get("/auth/permissions", response_model=PermissionsResponse)
def auth_permissions(principal: ApiPrincipal = Depends(current_principal)) -> PermissionsResponse:
    return PermissionsResponse(role=principal.role, permissions=sorted(principal.permissions))


@router.post("/auth/login", response_model=LoginResponse)
def native_login(body: LoginRequest, request: Request) -> LoginResponse:
    settings = request.app.state.settings
    if not settings.native_jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Native authentication is not configured",
        )
    email = str(body.email).lower()
    check_login_limited(email, settings)
    database = request.app.state.database
    try:
        account = database.find_native_account_by_email(email)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is unavailable",
        ) from exc
    password_hash = account.get("password_hash") if account else None
    if account is not None and account.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive. Contact your administrator.",
        )
    valid = (
        account is not None
        and account.get("status") == "active"
        and isinstance(password_hash, str)
        and verify_password(body.password, password_hash)
    )
    if not valid:
        record_login_failure(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    clear_login_failures(email)
    try:
        role = UserRole(account["role"])
        subject = account.get("native_subject") or account.get("auth0_sub") or account["user_id"]
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is not provisioned",
        ) from exc
    token, expires_in = create_access_token(subject, settings)
    principal = AuthMeResponse(
        subject=subject,
        email=account["email"],
        role=role,
        organization_id=account["organization_id"],
    )
    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        principal=principal,
    )


@router.post("/auth/register", response_model=AuthMeResponse)
def native_register(body: RegisterRequest, request: Request) -> AuthMeResponse:
    validate_password(body.password)
    token_hash = invitation_token_hash(body.invitation_token)
    database = request.app.state.database
    try:
        invitation = database.find_invitation_by_token_hash(token_hash)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is unavailable",
        ) from exc
    if invitation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation is invalid")
    email = str(body.email).lower()
    if invitation["email_normalized"] != email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email does not match the invitation")
    if not database.activate_native_account(
        user_id=invitation["user_id"],
        password_hash=hash_password(body.password),
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invitation cannot be activated")
    account = database.find_native_account_by_email(email)
    if account is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Account activation failed")
    native_subject = account.get("native_subject") or f"safer:{account['user_id']}"
    if not account.get("native_subject"):
        database.require_database()["safer_api_users"].update_one(
            {"user_id": account["user_id"]},
            {"$set": {"native_subject": native_subject, "updated_at": datetime.now(timezone.utc)}},
        )
    return AuthMeResponse(
        subject=native_subject,
        email=account["email"],
        role=UserRole(account["role"]),
        organization_id=account["organization_id"],
    )


@router.post("/auth/bootstrap-admin", response_model=AuthMeResponse)
def bootstrap_admin(body: BootstrapAdminRequest, request: Request) -> AuthMeResponse:
    settings = request.app.state.settings
    if not settings.admin_bootstrap_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Administrator bootstrap is not configured",
        )
    if not secrets.compare_digest(body.bootstrap_token, settings.admin_bootstrap_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid bootstrap token")
    validate_password(body.password)
    database = request.app.state.database
    if database.has_active_administrator():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An administrator already exists")
    email = str(body.email).lower()
    if database.find_native_account_by_email(email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Account already exists")
    user_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    native_subject = f"safer:{user_id}"
    document = {
        "user_id": user_id,
        "native_subject": native_subject,
        "email": email,
        "email_normalized": email,
        "password_hash": hash_password(body.password),
        "role": UserRole.ADMINISTRATOR.value,
        "organization_id": body.organization_id,
        "status": "active",
        "created_at": now,
        "updated_at": now,
    }
    try:
        database.create_native_account(document)
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Account already exists") from exc
    database.write_audit(
        organization_id=body.organization_id,
        actor_id=native_subject,
        action="auth.bootstrap_admin",
        target_id=user_id,
    )
    return AuthMeResponse(
        subject=native_subject,
        email=email,
        role=UserRole.ADMINISTRATOR,
        organization_id=body.organization_id,
    )


@router.post("/auth/logout")
def native_logout(request: Request, principal: ApiPrincipal = Depends(current_principal)) -> dict[str, str]:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token:
        claims = verify_access_token(token, request.app.state.settings)
        revoke_token(claims, request.app.state.settings)
    return {"status": "logged_out"}


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    email = str(body.email).lower()
    check_forgot_limited(email, settings)
    record_forgot_request(email)
    database = request.app.state.database
    token = generate_reset_token()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.reset_token_minutes)
    account = database.create_password_reset(
        email=email,
        token_hash=reset_token_hash(token),
        expires_at=expires_at,
    )
    if account is not None:
        try:
            from backend.api.email_provider import EmailDeliveryUnavailable, send_password_reset_email

            send_password_reset_email(settings, recipient=email, reset_token=token)
        except EmailDeliveryUnavailable:
            if settings.environment not in {"development", "test"}:
                logger.warning("password_reset_delivery_unavailable email=%s", email)
    response = {
        "message": "If an active account exists for this email, recovery instructions have been prepared."
    }
    if (
        account is not None
        and settings.environment in {"development", "test"}
        and settings.reset_dev_tokens
    ):
        response["development_reset_token"] = token
    return response


@router.post("/auth/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request) -> dict[str, str]:
    validate_password(body.password)
    now = datetime.now(timezone.utc)
    database = request.app.state.database
    token_hash = reset_token_hash(body.token)
    account = database.find_password_reset_account(token_hash, now)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password recovery link is invalid or has expired.",
        )
    consumed = database.consume_password_reset(
        user_id=account["user_id"],
        token_hash=token_hash,
        password_hash=hash_password(body.password),
        now=now,
    )
    if not consumed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password recovery link is invalid or has already been used.",
        )
    return {"message": "Your password was updated. Sign in with your new password."}


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def dashboard_overview(
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("dashboard:read")),
) -> DashboardOverviewResponse:
    database = request.app.state.database
    all_runs, run_count = database.list_owned_runs(
        principal, page=1, page_size=1, run_type=_visible_run_type(principal)
    )
    completed, completed_count = database.list_owned_runs(
        principal,
        page=1,
        page_size=1,
        run_type=_visible_run_type(principal),
        run_status="completed",
    )
    latest = database.get_owned_run(completed[0]["run_id"], principal) if completed else None
    result = latest.get("result") if latest else None
    safe_metrics = None
    if result is not None:
        safe_metrics = {
            key: result.get(key)
            for key in (
                "seed",
                "ticks",
                "jamming_enabled",
                "mesh_metrics",
                "safer_mae",
                "safer_rmse",
                "safer_valid_estimate_count",
                "arithmetic_mean_mae",
                "arithmetic_mean_rmse",
                "baseline_valid_estimate_count",
            )
        }
    trust_average = None
    if result is not None and (
        "trust:read" in principal.permissions
        or "trust:summary:read" in principal.permissions
    ):
        trust_states = result.get("trust_states", {})
        values = [
            value.get("expected_trust")
            for value in trust_states.values()
            if isinstance(value, dict) and isinstance(value.get("expected_trust"), (int, float))
        ]
        trust_average = sum(values) / len(values) if values else None
    return DashboardOverviewResponse(
        data_source="persisted_owned_runs",
        run_count=run_count,
        completed_run_count=completed_count,
        latest_run=_run_summary(all_runs[0]).model_dump(mode="json") if all_runs else None,
        metrics=safe_metrics,
        metrics_available=_has_valid_performance_metrics(result),
        mean_trust=trust_average,
    )


@router.get("/agents", response_model=PageResponse)
def list_agents(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    agent_id: str | None = None,
    principal: ApiPrincipal = Depends(require_permission("agents:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_run_result_items(
        "agents",
        principal,
        page=page,
        page_size=page_size,
        item_filter={"agent_id": agent_id} if agent_id else None,
        run_type=_visible_run_type(principal),
    )
    return _page(_result_items_with_run_context(rows), page, page_size, total)


@router.get("/agents/{agent_id}")
def get_agent(
    request: Request,
    agent_id: str,
    principal: ApiPrincipal = Depends(require_permission("agents:read")),
) -> dict[str, Any]:
    row, _ = request.app.state.database.list_run_result_items(
        "agents",
        principal,
        page=1,
        page_size=1,
        item_filter={"agent_id": agent_id},
        run_type=_visible_run_type(principal),
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    return row[0]["item"]


@router.get("/trust")
def list_trust(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    agent_id: str | None = None,
    principal: ApiPrincipal = Depends(require_permission("trust:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_trust_snapshots(
        principal,
        page=page,
        page_size=page_size,
        agent_id=agent_id,
        run_type=_visible_run_type(principal),
    )
    return _page(rows, page, page_size, total)


@router.get("/trust/history")
def trust_history(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    agent_id: str | None = None,
    principal: ApiPrincipal = Depends(require_permission("trust:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_trust_snapshots(
        principal,
        page=page,
        page_size=page_size,
        agent_id=agent_id,
        run_type=_visible_run_type(principal),
    )
    return _page(rows, page, page_size, total, availability="final_snapshot_per_run")


@router.get("/evidence", response_model=PageResponse)
def list_evidence(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    q: str | None = Query(default=None, max_length=80),
    principal: ApiPrincipal = Depends(require_permission("evidence:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_run_result_items(
        "evidence",
        principal,
        page=page,
        page_size=page_size,
        run_type=_visible_run_type(principal),
        search=q,
    )
    return _page(_result_items_with_run_context(rows), page, page_size, total)


@router.get("/evidence/{evidence_id}")
def get_evidence(
    request: Request,
    evidence_id: str,
    principal: ApiPrincipal = Depends(require_permission("evidence:read")),
) -> dict[str, Any]:
    row = request.app.state.database.find_run_result_item(
        "evidence",
        "id",
        evidence_id,
        principal,
        run_type=_visible_run_type(principal),
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found")
    return row["item"]


@router.get("/validations", response_model=PageResponse)
def list_validations(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("evidence:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_run_result_items(
        "validations",
        principal,
        page=page,
        page_size=page_size,
        run_type=_visible_run_type(principal),
    )
    return _page(_result_items_with_run_context(rows), page, page_size, total)


@router.get("/decisions", response_model=PageResponse)
def list_decisions(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("decisions:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_run_result_items(
        "decisions",
        principal,
        page=page,
        page_size=page_size,
        run_type=_visible_run_type(principal),
    )
    return _page(_result_items_with_run_context(rows), page, page_size, total)


@router.get("/decisions/latest", response_model=LatestDecisionResponse)
def latest_decision(
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("decisions:read")),
) -> LatestDecisionResponse:
    rows, _ = request.app.state.database.list_run_result_items(
        "decisions",
        principal,
        page=1,
        page_size=1,
        run_type=_visible_run_type(principal),
    )
    if not rows:
        return LatestDecisionResponse(available=False, decision=None)
    return LatestDecisionResponse(available=True, decision=rows[0]["item"])


@router.get("/network/overview", response_model=NetworkOverviewResponse)
def network_overview(
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("network:read")),
) -> NetworkOverviewResponse:
    runs, _ = request.app.state.database.list_owned_runs(
        principal,
        page=1,
        page_size=1,
        run_type=_visible_run_type(principal),
        run_status="completed",
    )
    latest = request.app.state.database.get_owned_run(runs[0]["run_id"], principal) if runs else None
    metrics = latest.get("result", {}).get("mesh_metrics") if latest else None
    return NetworkOverviewResponse(
        available=metrics is not None,
        source="completed_simulation" if metrics is not None else "unavailable",
        metrics=metrics,
    )


@router.get("/network/events", response_model=PageResponse)
def network_events(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("network:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_run_result_items(
        "network_events",
        principal,
        page=page,
        page_size=page_size,
        run_type=_visible_run_type(principal),
    )
    return _page(
        _result_items_with_run_context(rows),
        page,
        page_size,
        total,
        availability="persisted_run_events",
    )


@router.post("/simulations", response_model=RunSummary, status_code=status.HTTP_202_ACCEPTED)
def create_simulation(
    run_request: RunCreateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: ApiPrincipal = Depends(require_permission("simulations:run")),
) -> RunSummary:
    run, created = _create_run(request, run_request, principal, idempotency_key, "simulation")
    if not created:
        response.status_code = status.HTTP_200_OK
    return _run_summary(run)


@router.get("/simulations", response_model=PageResponse)
def list_simulations(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("simulations:run")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_owned_runs(
        principal, page=page, page_size=page_size, run_type="simulation"
    )
    return _page([_run_summary(row).model_dump(mode="json") for row in rows], page, page_size, total)


@router.get("/simulations/{run_id}", response_model=RunSummary)
def get_simulation(
    run_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("simulations:run")),
) -> RunSummary:
    run = _require_run(request, run_id, principal)
    if run.get("run_type") != "simulation":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return _run_summary(run)


@router.get("/simulations/{run_id}/status", response_model=RunSummary)
def simulation_status(
    run_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("simulations:run")),
) -> RunSummary:
    return get_simulation(run_id, request, principal)


@router.get("/simulations/{run_id}/results", response_model=RunResult)
def simulation_results(
    run_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("simulations:run")),
) -> RunResult:
    run = _require_run(request, run_id, principal)
    if run.get("run_type") != "simulation":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run["status"] in {"queued", "running"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run is not complete")
    return RunResult(
        run_id=run_id,
        status=run["status"],
        result=_authorized_result(run.get("result"), principal),
        failure_code=run.get("failure_code"),
    )


@router.get("/experiments", response_model=PageResponse)
def list_experiments(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("experiments:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    rows, total = request.app.state.database.list_owned_runs(
        principal, page=page, page_size=page_size, run_type="experiment"
    )
    return _page([_run_summary(row).model_dump(mode="json") for row in rows], page, page_size, total)


@router.post("/experiments", response_model=RunSummary, status_code=status.HTTP_202_ACCEPTED)
def create_experiment(
    run_request: RunCreateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: ApiPrincipal = Depends(require_permission("experiments:run")),
) -> RunSummary:
    if run_request.total_agents != 10 or run_request.byzantine_agents != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent composition controls are available only for operational simulations",
        )
    run, created = _create_run(request, run_request, principal, idempotency_key, "experiment")
    if not created:
        response.status_code = status.HTTP_200_OK
    return _run_summary(run)


@router.get("/experiments/{experiment_id}", response_model=RunResult)
def get_experiment(
    experiment_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("experiments:read")),
) -> RunResult:
    run = _require_run(request, experiment_id, principal)
    if run.get("run_type") != "experiment":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experiment not found")
    return RunResult(
        run_id=experiment_id,
        status=run["status"],
        result=_authorized_result(run.get("result"), principal),
        failure_code=run.get("failure_code"),
    )


@router.get("/experiments/{experiment_id}/status", response_model=RunSummary)
def experiment_status(
    experiment_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("experiments:read")),
) -> RunSummary:
    run = _require_run(request, experiment_id, principal)
    if run.get("run_type") != "experiment":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experiment not found")
    return _run_summary(run)


@router.get("/experiments/{experiment_id}/results", response_model=RunResult)
def experiment_results(
    experiment_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("experiments:read")),
) -> RunResult:
    run = _require_run(request, experiment_id, principal)
    if run.get("run_type") != "experiment":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experiment not found")
    if run["status"] in {"queued", "running"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Experiment is not complete")
    return RunResult(
        run_id=experiment_id,
        status=run["status"],
        result=_authorized_result(run.get("result"), principal),
        failure_code=run.get("failure_code"),
    )


@router.get("/reports", response_model=PageResponse)
def list_reports(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("reports:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    if principal.role is UserRole.ADMINISTRATOR:
        audit = request.app.state.database.require_database()["safer_api_audit"]
        query = {
            "organization_id": principal.organization_id,
        }
        total = audit.count_documents(query)
        rows = list(
            audit.find(query, {"audit_id": 1, "actor_id": 1, "action": 1,
                               "target_id": 1, "outcome": 1, "created_at": 1})
            .sort("created_at", -1)
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        reports = [
            {
                "report_id": row.get("audit_id") or f"audit-{row['_id']}",
                "run_type": "administrative",
                "category": "Administrative and audit",
                "created_at": row["created_at"],
                "completed_at": row["created_at"],
                "configuration": {
                    "action": row.get("action"),
                    "actor_id": row.get("actor_id"),
                    "target_id": row.get("target_id"),
                    "outcome": row.get("outcome"),
                },
            }
            for row in rows
        ]
        return _page(reports, page, page_size, total)
    rows, total = request.app.state.database.list_owned_runs(
        principal,
        page=page,
        page_size=page_size,
        run_type=_visible_run_type(principal),
        run_status="completed",
    )
    reports = [
        {
            "report_id": row["run_id"],
            "run_type": row["run_type"],
            "created_at": row["created_at"],
            "completed_at": row.get("completed_at"),
            "configuration": row["configuration"],
        }
        for row in rows
    ]
    return _page(reports, page, page_size, total)


@router.get("/reports/{report_id}")
def get_report(
    report_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("reports:read")),
) -> dict[str, Any]:
    if principal.role is UserRole.ADMINISTRATOR:
        audit = request.app.state.database.require_database()["safer_api_audit"]
        row = audit.find_one(
            {
                "audit_id": report_id,
                "organization_id": principal.organization_id,
            },
            {"_id": 0},
        )
        if row is None and report_id.startswith("audit-"):
            try:
                legacy_id = ObjectId(report_id.removeprefix("audit-"))
                row = audit.find_one(
                    {
                        "_id": legacy_id,
                        "organization_id": principal.organization_id,
                        "audit_id": {"$exists": False},
                    },
                    {"_id": 0},
                )
            except (InvalidId, TypeError, ValueError):
                row = None
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        return {
            "report_id": report_id,
            "run_type": "administrative",
            "category": "Administrative and audit",
            "configuration": {
                "action": row.get("action"),
                "actor_id": row.get("actor_id"),
                "target_id": row.get("target_id"),
                "outcome": row.get("outcome"),
            },
            "created_at": row["created_at"],
            "completed_at": row["created_at"],
            "result": None,
        }
    run = _require_run(request, report_id, principal)
    if principal.role is UserRole.RESEARCHER and run.get("run_type") != "experiment":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    if principal.role is UserRole.OPERATIONS_CONTROLLER and run.get("run_type") != "simulation":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    if run["status"] != "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Report is not available")
    return {
        "report_id": report_id,
        "run_type": run["run_type"],
        "configuration": run["configuration"],
        "created_at": run["created_at"],
        "completed_at": run.get("completed_at"),
        "result": _authorized_result(run.get("result"), principal),
    }


@router.get("/reports/{report_id}/export")
def export_report(
    report_id: str,
    request: Request,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    principal: ApiPrincipal = Depends(require_permission("reports:export")),
) -> Response:
    run = _require_run(request, report_id, principal)
    if run.get("run_type") != "experiment":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    if run["status"] != "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Report is not available")
    report = {
        "report_id": report_id,
        "run_type": run["run_type"],
        "configuration": run["configuration"],
        "created_at": run["created_at"].isoformat(),
        "completed_at": run.get("completed_at").isoformat() if run.get("completed_at") else None,
        "result": _authorized_result(run.get("result"), principal),
    }
    if format == "json":
        content = json.dumps(report, indent=2, allow_nan=False)
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="safer-report.json"'},
        )
    result = report.get("result") or {}
    rows = [
        ("metric", "value"),
        ("run_id", report_id),
        ("seed", result.get("seed", "N/A")),
        ("ticks", result.get("ticks", "N/A")),
        ("jamming_enabled", result.get("jamming_enabled", "N/A")),
        ("safer_mae", result.get("safer_mae") if result.get("safer_mae") is not None else "N/A"),
        ("safer_rmse", result.get("safer_rmse") if result.get("safer_rmse") is not None else "N/A"),
        (
            "arithmetic_mean_mae",
            result.get("arithmetic_mean_mae")
            if result.get("arithmetic_mean_mae") is not None
            else "N/A",
        ),
        (
            "arithmetic_mean_rmse",
            result.get("arithmetic_mean_rmse")
            if result.get("arithmetic_mean_rmse") is not None
            else "N/A",
        ),
    ]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        writer.writerow(
            [
                f"'{value}" if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value
                for value in row
            ]
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="safer-report.csv"'},
    )


@router.post("/admin/demo/seed")
def seed_demo(
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:manage")),
) -> dict[str, Any]:
    from experiments.scripts.seed_demo_data import seed_demo_data

    result = seed_demo_data(request.app.state.settings, request.app.state.database)
    return result


@router.post("/admin/demo/reset")
def reset_demo(
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:manage")),
) -> dict[str, Any]:
    from experiments.scripts.seed_demo_data import reset_demo_data

    result = reset_demo_data(request.app.state.database)
    database = request.app.state.database.require_database()
    database["safer_api_audit"].insert_one({
        "organization_id": principal.organization_id,
        "actor_id": principal.subject,
        "action": "demo.reset_requested",
        "target_id": "demo-safer",
        "outcome": "success",
        "created_at": datetime.now(timezone.utc),
    })
    return result


@router.get("/admin/users", response_model=PageResponse)
def list_users(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("admin:users:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    users = request.app.state.database.require_database()["safer_api_users"]
    query = {"organization_id": principal.organization_id}
    total = users.count_documents(query)
    rows = list(
        users.find(
            query,
            {
                "_id": 0,
                "user_id": 1,
                "email": 1,
                "role": 1,
                "status": 1,
                "created_at": 1,
                "updated_at": 1,
            },
        )
        .sort("created_at", -1)
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    return _page(rows, page, page_size, total)


@router.post(
    "/admin/users/invitations",
    status_code=status.HTTP_201_CREATED,
    response_model=InvitationResponse,
)
def invite_user(
    body: InvitationRequest,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:invite")),
) -> InvitationResponse:
    if body.role is UserRole.ADMINISTRATOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator accounts must be provisioned out of band",
        )
    database = request.app.state.database.require_database()
    users = database["safer_api_users"]
    now = datetime.now(timezone.utc)
    user_id = str(uuid.uuid4())
    email = str(body.email).lower()
    invitation_token = generate_invitation_token()
    invitation = {
        "user_id": user_id,
        "native_subject": f"safer:{user_id}",
        "email": email,
        "email_normalized": email,
        "native_invitation_token_hash": invitation_token_hash(invitation_token),
        "role": body.role.value,
        "organization_id": principal.organization_id,
        "status": "invited",
        "created_at": now,
        "updated_at": now,
    }
    try:
        users.insert_one(invitation)
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Account already exists") from exc
    request.app.state.database.write_audit(
        organization_id=principal.organization_id,
        actor_id=principal.subject,
        action="user.invite",
        target_id=user_id,
    )
    return InvitationResponse(
        user_id=user_id,
        email=email,
        role=body.role,
        status="invited",
        invitation_token=invitation_token,
    )


def _find_own_admin_account(users: Any, principal: ApiPrincipal) -> dict[str, Any] | None:
    return users.find_one(
        {
            "$or": [
                {"native_subject": principal.subject},
                {"auth0_sub": principal.subject},
                {"user_id": principal.subject},
            ],
            "organization_id": principal.organization_id,
        },
        {"_id": 0, "user_id": 1},
    )


@router.post("/admin/users/{user_id}/password-reset", response_model=InvitationResponse)
def reset_native_password(
    user_id: str,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:manage")),
) -> InvitationResponse:
    users = request.app.state.database.require_database()["safer_api_users"]
    own_account = _find_own_admin_account(users, principal)
    if own_account and own_account.get("user_id") == user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrators cannot reset their own account here",
        )
    account = users.find_one(
        {"user_id": user_id, "organization_id": principal.organization_id},
        {"_id": 0, "email": 1, "role": 1},
    )
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    invitation_token = generate_invitation_token()
    result = users.update_one(
        {"user_id": user_id, "organization_id": principal.organization_id},
        {
            "$set": {
                "status": "invited",
                "native_subject": account.get("native_subject") or f"safer:{user_id}",
                "native_invitation_token_hash": invitation_token_hash(invitation_token),
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    if result.matched_count != 1:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    request.app.state.database.write_audit(
        organization_id=principal.organization_id,
        actor_id=principal.subject,
        action="user.password_reset",
        target_id=user_id,
    )
    return InvitationResponse(
        user_id=user_id,
        email=account["email"],
        role=UserRole(account["role"]),
        status="invited",
        invitation_token=invitation_token,
    )


@router.patch("/admin/users/{user_id}/role")
def update_user_role(
    user_id: str,
    body: RoleUpdateRequest,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:manage")),
) -> dict[str, Any]:
    if body.role is UserRole.ADMINISTRATOR:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role change is not permitted")
    users = request.app.state.database.require_database()["safer_api_users"]
    own_account = _find_own_admin_account(users, principal)
    if own_account and own_account.get("user_id") == user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrators cannot change their own role")
    result = users.update_one(
        {"user_id": user_id, "organization_id": principal.organization_id},
        {"$set": {"role": body.role.value, "updated_at": datetime.now(timezone.utc)}},
    )
    if result.matched_count != 1:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    request.app.state.database.write_audit(
        organization_id=principal.organization_id,
        actor_id=principal.subject,
        action="user.role_change",
        target_id=user_id,
    )
    return {"user_id": user_id, "role": body.role.value}


@router.patch("/admin/users/{user_id}/status")
def update_user_status(
    user_id: str,
    body: AccountStatusRequest,
    request: Request,
    principal: ApiPrincipal = Depends(require_permission("admin:users:manage")),
) -> dict[str, Any]:
    users = request.app.state.database.require_database()["safer_api_users"]
    own_account = _find_own_admin_account(users, principal)
    if body.status == "disabled" and own_account and own_account.get("user_id") == user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrators cannot disable their own account")
    result = users.update_one(
        {"user_id": user_id, "organization_id": principal.organization_id},
        {"$set": {"status": body.status, "updated_at": datetime.now(timezone.utc)}},
    )
    if result.matched_count != 1:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    request.app.state.database.write_audit(
        organization_id=principal.organization_id,
        actor_id=principal.subject,
        action=f"user.status_{body.status}",
        target_id=user_id,
    )
    return {"user_id": user_id, "status": body.status}


@router.get("/admin/audit", response_model=PageResponse)
def admin_audit(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    principal: ApiPrincipal = Depends(require_permission("admin:audit:read")),
) -> PageResponse:
    _check_page_size(request, page_size)
    audit = request.app.state.database.require_database()["safer_api_audit"]
    query = {"organization_id": principal.organization_id}
    total = audit.count_documents(query)
    rows = list(
        audit.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    return _page(rows, page, page_size, total)
