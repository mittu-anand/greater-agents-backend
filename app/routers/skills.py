from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import AgentSkill, AgentSkillAssignment
from app.schemas import AgentSkillCreate, AgentSkillUpdate, AgentSkillOut

router = APIRouter(prefix="/skills", tags=["skills"])


@router.get("", response_model=list[AgentSkillOut])
async def list_skills(
    category: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(AgentSkill)
    if search:
        q = q.where(AgentSkill.display_name.ilike(f"%{search}%"))
    result = await db.execute(q)
    skills = result.scalars().all()
    if category:
        skills = [s for s in skills if category in (s.categories or [])]
    return skills


@router.post("", response_model=AgentSkillOut, status_code=201)
async def create_skill(body: AgentSkillCreate, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(AgentSkill).where(AgentSkill.name == body.name))
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"Skill '{body.name}' already exists")
    data = body.model_dump()
    data["tools"] = [t.model_dump() for t in body.tools]
    skill = AgentSkill(**data)
    db.add(skill)
    await db.commit()
    await db.refresh(skill)
    return skill


@router.get("/{skill_id}", response_model=AgentSkillOut)
async def get_skill(skill_id: str, db: AsyncSession = Depends(get_db)):
    skill = await db.get(AgentSkill, skill_id)
    if not skill:
        raise HTTPException(404, "Skill not found")
    return skill


@router.patch("/{skill_id}", response_model=AgentSkillOut)
async def update_skill(skill_id: str, body: AgentSkillUpdate, db: AsyncSession = Depends(get_db)):
    skill = await db.get(AgentSkill, skill_id)
    if not skill:
        raise HTTPException(404, "Skill not found")
    data = body.model_dump(exclude_none=True)
    if "tools" in data:
        data["tools"] = [t.model_dump() if hasattr(t, "model_dump") else t for t in data["tools"]]
    for k, v in data.items():
        setattr(skill, k, v)
    await db.commit()
    await db.refresh(skill)
    return skill


@router.delete("/{skill_id}", status_code=204)
async def delete_skill(skill_id: str, db: AsyncSession = Depends(get_db)):
    skill = await db.get(AgentSkill, skill_id)
    if not skill:
        raise HTTPException(404, "Skill not found")
    refs = await db.execute(select(AgentSkillAssignment).where(AgentSkillAssignment.skill_id == skill_id).limit(1))
    if refs.scalar_one_or_none():
        raise HTTPException(409, "Skill is assigned to agents")
    await db.delete(skill)
    await db.commit()
