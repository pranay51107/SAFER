from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRole(str, Enum):
    OPERATIONS_CONTROLLER = "OPERATIONS_CONTROLLER"
    SECURITY_ANALYST = "SECURITY_ANALYST"
    RESEARCHER = "RESEARCHER"
    ADMINISTRATOR = "ADMINISTRATOR"


ROLE_PERMISSIONS: dict[UserRole, frozenset[str]] = {
    UserRole.OPERATIONS_CONTROLLER: frozenset(
        {
            "dashboard:read",
            "agents:read",
            "network:read",
            "decisions:read",
            "simulations:run",
            "reports:read",
            "trust:summary:read",
        }
    ),
    UserRole.SECURITY_ANALYST: frozenset(
        {
            "dashboard:read",
            "agents:read",
            "network:read",
            "trust:read",
            "evidence:read",
            "decisions:read",
            "reports:read",
        }
    ),
    UserRole.RESEARCHER: frozenset(
        {"dashboard:read", "experiments:read", "experiments:run", "reports:read", "reports:export"}
    ),
    UserRole.ADMINISTRATOR: frozenset(
        {
            "admin:users:read",
            "admin:users:invite",
            "admin:users:manage",
            "admin:audit:read",
            "reports:read",
        }
    ),
}


class ApiPrincipal(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str
    email: EmailStr
    role: UserRole
    organization_id: str
    permissions: frozenset[str]


class PageResponse(BaseModel):
    items: list[dict[str, Any]]
    page: int
    page_size: int
    total: int
    availability: str = "available"


class AuthMeResponse(BaseModel):
    subject: str
    email: EmailStr
    role: UserRole
    organization_id: str


class PermissionsResponse(BaseModel):
    role: UserRole
    permissions: list[str]


class DashboardOverviewResponse(BaseModel):
    data_source: str
    run_count: int
    completed_run_count: int
    latest_run: dict[str, Any] | None
    metrics: dict[str, Any] | None
    metrics_available: bool
    mean_trust: float | None


class NetworkOverviewResponse(BaseModel):
    available: bool
    source: str
    metrics: dict[str, Any] | None


class LatestDecisionResponse(BaseModel):
    available: bool
    decision: dict[str, Any] | None


class RunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticks: int = Field(default=10, ge=1, le=100)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    jamming_enabled: bool = True


class RunSummary(BaseModel):
    run_id: str
    status: str
    created_at: datetime
    updated_at: datetime
    configuration: RunCreateRequest
    failure_code: str | None = None


class RunResult(BaseModel):
    run_id: str
    status: str
    result: dict[str, Any] | None = None
    failure_code: str | None = None


class InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: UserRole


class InvitationResponse(BaseModel):
    user_id: str
    email: EmailStr
    role: UserRole
    status: str
    invitation_token: str | None = None


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    principal: AuthMeResponse


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitation_token: str = Field(min_length=32, max_length=256)
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)


class BootstrapAdminRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bootstrap_token: str = Field(min_length=32, max_length=512)
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)
    organization_id: str = Field(min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=32, max_length=256)
    password: str = Field(min_length=12, max_length=1024)


class RoleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole


class AccountStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern="^(active|disabled)$")


class ErrorResponse(BaseModel):
    error: str
    message: str
    request_id: str | None = None
