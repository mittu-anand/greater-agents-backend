from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import LLM, FarmLLMAssignment, Agent
from app.schemas import LLMCreate, LLMOut, FarmLLMAssign

router = APIRouter(tags=["llms"])


@router.get("/llms", response_model=list[LLMOut])
async def list_llms(
    provider: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(LLM)
    if provider:
        q = q.where(LLM.provider == provider)
    if search:
        q = q.where(LLM.display_name.ilike(f"%{search}%"))
    result = await db.execute(q)
    return result.scalars().all()


@router.post("/llms", response_model=LLMOut, status_code=201)
async def create_llm(body: LLMCreate, db: AsyncSession = Depends(get_db)):
    llm = LLM(**body.model_dump(), is_global=True)
    db.add(llm)
    await db.commit()
    await db.refresh(llm)
    return llm


@router.delete("/llms/{llm_id}", status_code=204)
async def delete_llm(llm_id: str, db: AsyncSession = Depends(get_db)):
    llm = await db.get(LLM, llm_id)
    if not llm:
        raise HTTPException(404, "LLM not found")
    agents = await db.execute(select(Agent).where(Agent.model_id == llm_id).limit(1))
    if agents.scalar_one_or_none():
        raise HTTPException(409, "LLM is referenced by agents")
    await db.delete(llm)
    await db.commit()


@router.get("/llms/{llm_id}/agents", response_model=list)
async def get_llm_agents(llm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Agent).where(Agent.model_id == llm_id))
    agents = result.scalars().all()
    return [{"id": a.id, "name": a.name, "status": a.status, "farm_id": a.farm_id} for a in agents]


# Farm LLM assignments
@router.get("/farms/{farm_id}/llms", response_model=list[LLMOut])
async def get_farm_llms(farm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(LLM).join(FarmLLMAssignment).where(FarmLLMAssignment.farm_id == farm_id)
    )
    return result.scalars().all()


@router.post("/farms/{farm_id}/llms/{llm_id}", response_model=LLMOut)
async def assign_llm_to_farm(farm_id: str, llm_id: str, body: FarmLLMAssign, db: AsyncSession = Depends(get_db)):
    llm = await db.get(LLM, llm_id)
    if not llm:
        raise HTTPException(404, "LLM not found")
    existing = await db.get(FarmLLMAssignment, (farm_id, llm_id))
    if existing:
        existing.is_default = body.is_default
    else:
        db.add(FarmLLMAssignment(farm_id=farm_id, llm_id=llm_id, is_default=body.is_default))
    await db.commit()
    return llm


@router.delete("/farms/{farm_id}/llms/{llm_id}", status_code=204)
async def unassign_llm_from_farm(farm_id: str, llm_id: str, db: AsyncSession = Depends(get_db)):
    assignment = await db.get(FarmLLMAssignment, (farm_id, llm_id))
    if not assignment:
        raise HTTPException(404, "Assignment not found")
    agents = await db.execute(
        select(Agent).where(Agent.farm_id == farm_id, Agent.model_id == llm_id).limit(1)
    )
    if agents.scalar_one_or_none():
        raise HTTPException(409, "Agents in this farm reference this LLM")
    await db.delete(assignment)
    await db.commit()
