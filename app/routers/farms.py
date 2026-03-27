from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import Farm
from app.schemas import FarmCreate, FarmUpdate, FarmOut

router = APIRouter(prefix="/farms", tags=["farms"])

@router.get("", response_model=list[FarmOut])
async def list_farms(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Farm).order_by(Farm.created_at.desc()))
    return result.scalars().all()

@router.post("", response_model=FarmOut, status_code=201)
async def create_farm(body: FarmCreate, db: AsyncSession = Depends(get_db)):
    farm = Farm(**body.model_dump())
    db.add(farm)
    await db.commit()
    await db.refresh(farm)
    return farm

@router.get("/{farm_id}", response_model=FarmOut)
async def get_farm(farm_id: str, db: AsyncSession = Depends(get_db)):
    farm = await db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "Farm not found")
    return farm

@router.patch("/{farm_id}", response_model=FarmOut)
async def update_farm(farm_id: str, body: FarmUpdate, db: AsyncSession = Depends(get_db)):
    farm = await db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "Farm not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(farm, k, v)
    await db.commit()
    await db.refresh(farm)
    return farm

@router.delete("/{farm_id}", status_code=204)
async def delete_farm(farm_id: str, db: AsyncSession = Depends(get_db)):
    farm = await db.get(Farm, farm_id)
    if not farm:
        raise HTTPException(404, "Farm not found")
    await db.delete(farm)
    await db.commit()
