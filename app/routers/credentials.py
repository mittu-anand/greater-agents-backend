"""
Credentials router.

When the credential service is running (CREDENTIAL_SERVICE_URL reachable):
  - Secrets are stored there, DB only holds a reference path
  - Reference format: "cred-svc:/farms/{farm_id}/credentials/{name}"

When the credential service is not running (fallback):
  - Secrets stored directly in DB (dev mode)
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import Credential
from app.schemas import CredentialCreate, CredentialOut, CredentialTestResult
from app.services.credential_client import get_secret, set_secret, delete_secret, is_available

router = APIRouter(tags=["credentials"])

CRED_SVC_PREFIX = "cred-svc:"


def _secret_path(farm_id: str, name: str) -> str:
    return f"/farms/{farm_id}/credentials/{name}"


@router.get("/farms/{farm_id}/credentials", response_model=list[CredentialOut])
async def list_credentials(farm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Credential).where(Credential.farm_id == farm_id))
    return result.scalars().all()


@router.post("/farms/{farm_id}/credentials", response_model=CredentialOut, status_code=201)
async def create_credential(farm_id: str, body: CredentialCreate, db: AsyncSession = Depends(get_db)):
    svc_up = await is_available()

    if svc_up and body.secret:
        path = _secret_path(farm_id, body.name)
        await set_secret(path, body.secret)
        stored_secret = f"{CRED_SVC_PREFIX}{path}"
    else:
        stored_secret = body.secret  # fallback: store in DB

    cred = Credential(
        farm_id=farm_id,
        name=body.name,
        provider=body.provider,
        cred_type=body.cred_type,
        secret=stored_secret,
    )
    db.add(cred)
    await db.commit()
    await db.refresh(cred)
    return cred


@router.post("/credentials/{cred_id}/test", response_model=CredentialTestResult)
async def test_credential(cred_id: str, db: AsyncSession = Depends(get_db)):
    cred = await db.get(Credential, cred_id)
    if not cred:
        raise HTTPException(404, "Credential not found")
    secret = await resolve_credential_secret(cred)
    return CredentialTestResult(ok=bool(secret))


@router.delete("/credentials/{cred_id}", status_code=204)
async def delete_credential(cred_id: str, db: AsyncSession = Depends(get_db)):
    cred = await db.get(Credential, cred_id)
    if not cred:
        raise HTTPException(404, "Credential not found")
    if cred.secret and cred.secret.startswith(CRED_SVC_PREFIX):
        path = cred.secret[len(CRED_SVC_PREFIX):]
        await delete_secret(path)
    await db.delete(cred)
    await db.commit()


async def resolve_credential_secret(cred: Credential) -> str:
    """Resolve the actual secret value from wherever it's stored."""
    if not cred or not cred.secret:
        return ""
    if cred.secret.startswith(CRED_SVC_PREFIX):
        path = cred.secret[len(CRED_SVC_PREFIX):]
        return await get_secret(path)
    return cred.secret  # plain DB value (fallback/dev mode)


async def get_credential_secret(cred_id: str, db: AsyncSession) -> str:
    """Helper used by other routers to get the actual secret value."""
    cred = await db.get(Credential, cred_id)
    if not cred:
        return ""
    return await resolve_credential_secret(cred)
