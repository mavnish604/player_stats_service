import secrets

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

from player_stats.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(api_key: str | None = Security(api_key_header)) -> str | None:
    """Validate X-API-Key against configured PLAYER_STATS_API_KEYS.

    If PLAYER_STATS_API_KEYS is not configured, requests are allowed (for local dev).
    In production, always set PLAYER_STATS_API_KEYS to one or more secret keys.
    """
    configured_keys = settings.api_keys_list
    if not configured_keys:
        return None

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header.",
        )

    if not any(secrets.compare_digest(api_key, valid) for valid in configured_keys):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API key.",
        )

    return api_key
