"""
Infisical secret management integration.

Secrets are stored in Infisical, not in the database.
The DB only stores the Infisical path (reference), never the actual secret.

Secret paths follow the convention:
  /farms/{farm_id}/ssh-key          → SSH private key for a server
  /farms/{farm_id}/credentials/{name} → API keys, tokens etc.
  /llms/{llm_id}/api-key            → LLM provider API keys

Usage:
  from app.services.infisical import get_secret, set_secret, delete_secret
"""

import httpx
import logging
import os
from app.config import settings

log = logging.getLogger("infisical")

INFISICAL_URL        = os.getenv("INFISICAL_URL", "http://localhost:8888")
INFISICAL_TOKEN      = os.getenv("INFISICAL_TOKEN", "")   # machine identity token
INFISICAL_PROJECT_ID = os.getenv("INFISICAL_PROJECT_ID", "")
INFISICAL_ENV        = os.getenv("INFISICAL_ENV", "dev")


class InfisicalError(Exception):
    pass


def _headers() -> dict:
    if not INFISICAL_TOKEN:
        raise InfisicalError(
            "INFISICAL_TOKEN not set. "
            "Create a machine identity in Infisical and set INFISICAL_TOKEN in .env"
        )
    return {"Authorization": f"Bearer {INFISICAL_TOKEN}"}


async def get_secret(secret_path: str) -> str:
    """Retrieve a secret value from Infisical by path."""
    if not INFISICAL_PROJECT_ID:
        raise InfisicalError("INFISICAL_PROJECT_ID not set in .env")

    # Path format: /farms/abc123/ssh-key → key name = "ssh-key", folder = "/farms/abc123"
    parts = secret_path.rsplit("/", 1)
    folder = parts[0] if len(parts) == 2 else "/"
    key    = parts[1] if len(parts) == 2 else parts[0]

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            f"{INFISICAL_URL}/api/v3/secrets/raw/{key}",
            headers=_headers(),
            params={
                "workspaceId": INFISICAL_PROJECT_ID,
                "environment": INFISICAL_ENV,
                "secretPath": folder,
            },
        )
        if resp.status_code == 404:
            raise InfisicalError(f"Secret not found: {secret_path}")
        if not resp.is_success:
            raise InfisicalError(f"Infisical error {resp.status_code}: {resp.text}")
        return resp.json()["secret"]["secretValue"]


async def set_secret(secret_path: str, value: str) -> None:
    """Create or update a secret in Infisical."""
    if not INFISICAL_PROJECT_ID:
        raise InfisicalError("INFISICAL_PROJECT_ID not set in .env")

    parts = secret_path.rsplit("/", 1)
    folder = parts[0] if len(parts) == 2 else "/"
    key    = parts[1] if len(parts) == 2 else parts[0]

    async with httpx.AsyncClient(timeout=10) as client:
        # Try update first, then create
        for method in ("PATCH", "POST"):
            resp = await client.request(
                method,
                f"{INFISICAL_URL}/api/v3/secrets/raw/{key}",
                headers=_headers(),
                json={
                    "workspaceId": INFISICAL_PROJECT_ID,
                    "environment": INFISICAL_ENV,
                    "secretPath": folder,
                    "secretValue": value,
                    "type": "shared",
                },
            )
            if resp.is_success:
                return
            if method == "PATCH" and resp.status_code in (404, 400):
                continue  # secret doesn't exist yet, try POST
            raise InfisicalError(f"Infisical error {resp.status_code}: {resp.text}")


async def delete_secret(secret_path: str) -> None:
    """Delete a secret from Infisical."""
    if not INFISICAL_PROJECT_ID:
        return  # silently skip if not configured

    parts = secret_path.rsplit("/", 1)
    folder = parts[0] if len(parts) == 2 else "/"
    key    = parts[1] if len(parts) == 2 else parts[0]

    async with httpx.AsyncClient(timeout=10) as client:
        await client.delete(
            f"{INFISICAL_URL}/api/v3/secrets/raw/{key}",
            headers=_headers(),
            params={
                "workspaceId": INFISICAL_PROJECT_ID,
                "environment": INFISICAL_ENV,
                "secretPath": folder,
            },
        )


def is_configured() -> bool:
    """Returns True if Infisical is configured and should be used."""
    return bool(INFISICAL_TOKEN and INFISICAL_PROJECT_ID)


async def get_secret_or_fallback(secret_path: str, fallback: str) -> str:
    """
    Try Infisical first. If not configured or secret not found, return fallback.
    This allows gradual migration — existing DB secrets still work.
    """
    if not is_configured():
        return fallback
    try:
        return await get_secret(secret_path)
    except InfisicalError as e:
        log.debug("Infisical fallback for %s: %s", secret_path, e)
        return fallback
