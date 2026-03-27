from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import Credential
from app.schemas import CredentialCreate, CredentialOut, CredentialTestResult

router = APIRouter(tags=["credentials"])

@router.get("/farms/{farm_id}/credentials", response_model=list[CredentialOut])
async def list_credentials(farm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Credential).where(Credential.farm_id == farm_id))
    return result.scalars().all()

@router.post("/farms/{farm_id}/credentials", response_model=CredentialOut, status_code=201)
async def create_credential(farm_id: str, body: CredentialCreate, db: AsyncSession = Depends(get_db)):
    cred = Credential(farm_id=farm_id, **body.model_dump())
    db.add(cred)
    await db.commit()
    await db.refresh(cred)
    return cred

@router.post("/credentials/{cred_id}/test", response_model=CredentialTestResult)
async def test_credential(cred_id: str, db: AsyncSession = Depends(get_db)):
    cred = await db.get(Credential, cred_id)
    if not cred:
        raise HTTPException(404, "Credential not found")
    return CredentialTestResult(ok=bool(cred.secret))

@router.delete("/credentials/{cred_id}", status_code=204)
async def delete_credential(cred_id: str, db: AsyncSession = Depends(get_db)):
    cred = await db.get(Credential, cred_id)
    if not cred:
        raise HTTPException(404, "Credential not found")
    await db.delete(cred)
    await db.commit()
