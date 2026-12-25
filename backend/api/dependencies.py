from __future__ import annotations

from collections.abc import Callable
import logging

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from backend.api.auth import verify_access_token
from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, UserRole

bearer_scheme = HTTPBearer(auto_error=False)
logger = logging.getLogger("safer.api.authorization")


def current_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> ApiPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    settings = request.app.state.settings
    claims = verify_access_token(
        credentials.credentials,
        settings,
    )
    database = request.app.state.database
    try:
        account = database.authenticate_native_subject(subject=claims["sub"])
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is unavailable",
        ) from exc
    if account is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is not active")
    try:
        role = UserRole(account["role"])
        organization_id = account["organization_id"]
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is not provisioned") from exc
    return ApiPrincipal(
        subject=claims["sub"],
        email=account["email"],
        role=role,
        organization_id=organization_id,
        permissions=ROLE_PERMISSIONS[role],
    )


def require_permission(permission: str) -> Callable:
    def dependency(principal: ApiPrincipal = Depends(current_principal)) -> ApiPrincipal:
        if permission not in principal.permissions:
            logger.info(
                "authorization_denied subject=%s role=%s permission=%s",
                principal.subject,
                principal.role.value,
                permission,
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
        return principal

    return dependency
