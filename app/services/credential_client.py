"""
Client for the greater-agents-credential-service.

The backend never stores or handles raw secrets — it delegates
all secret operations to the credential service via HTTP.
"""

import httpx
import os
import logging

log = logging.getLogger("credential_client")

CREDENTIAL_SERVICE_URL = os.getenv("CREDENTIAL_SERVICE_URL", "http://localhost:8002")


async def get_secret(path: str) -> str:
    """Retrieve a secret. Returns empty string if not found or service unavailable."""
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{CREDENTIAL_SERVICE_URL}/secrets{path}")
            if resp.status_code == 404:
                return ""
            resp.raise_for_status()
            return resp.json()["value"]
    except Exception as e:
        log.warning("Credential service unavailable, falling back to empty: %s", e)
        return ""


async def set_secret(path: str, value: str) -> None:
    """Store a secret in the credential service."""
    async with httpx.AsyncClient(timeout=5) as client:
        resp = await client.put(
            f"{CREDENTIAL_SERVICE_URL}/secrets{path}",
            json={"value": value},
        )
        resp.raise_for_status()


async def delete_secret(path: str) -> None:
    """Delete a secret from the credential service."""
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            await client.delete(f"{CREDENTIAL_SERVICE_URL}/secrets{path}")
    except Exception as e:
        log.warning("Failed to delete secret %s: %s", path, e)


async def is_available() -> bool:
    """Check if the credential service is reachable."""
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{CREDENTIAL_SERVICE_URL}/health")
            return resp.is_success
    except Exception:
        return False
