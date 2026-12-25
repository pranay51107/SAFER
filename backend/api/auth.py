from __future__ import annotations

import logging
from typing import Any

from backend.api.native_auth import verify_access_token as verify_native_access_token

from backend.api.settings import ApiSettings

logger = logging.getLogger("safer.api.auth")


def verify_access_token(
    token: str,
    settings: ApiSettings,
    jwks_client: Any | None = None,
) -> dict[str, Any]:
    del jwks_client
    return verify_native_access_token(token, settings)
