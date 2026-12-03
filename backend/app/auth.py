from fastapi import Header, HTTPException

from .config import settings


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    if settings.app_api_key and x_api_key != settings.app_api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")