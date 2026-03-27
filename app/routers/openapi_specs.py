from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import OpenApiSpec, AgentTool
from app.schemas import OpenApiSpecCreate, OpenApiSpecOut, OpenApiEndpoint

router = APIRouter(prefix="/openapi-specs", tags=["openapi-specs"])


async def _fetch_spec(url: str) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        try:
            return resp.json()
        except Exception:
            import yaml
            return yaml.safe_load(resp.text)


def _parse_endpoints(spec: dict) -> list[dict]:
    endpoints = []
    for path, methods in (spec.get("paths") or {}).items():
        for method, op in methods.items():
            if method.upper() in ("GET","POST","PUT","PATCH","DELETE","OPTIONS"):
                endpoints.append({
                    "method": method.upper(),
                    "path": path,
                    "operation_id": op.get("operationId"),
                    "summary": op.get("summary"),
                    "parameter_count": len(op.get("parameters", [])),
                })
    return endpoints


@router.get("", response_model=list[OpenApiSpecOut])
async def list_specs(
    category: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(OpenApiSpec)
    if search:
        q = q.where(OpenApiSpec.display_name.ilike(f"%{search}%"))
    result = await db.execute(q)
    specs = result.scalars().all()
    if category:
        specs = [s for s in specs if category in (s.categories or [])]
    return specs


@router.post("", response_model=OpenApiSpecOut, status_code=201)
async def create_spec(body: OpenApiSpecCreate, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(OpenApiSpec).where(OpenApiSpec.name == body.name))
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"Spec '{body.name}' already exists")
    try:
        content = await _fetch_spec(body.spec_url)
    except Exception as e:
        raise HTTPException(422, f"Could not fetch spec: {e}")
    spec = OpenApiSpec(**body.model_dump(), spec_content=content, last_synced_at=datetime.now(timezone.utc))
    db.add(spec)
    await db.commit()
    await db.refresh(spec)
    return spec


@router.get("/{spec_id}", response_model=OpenApiSpecOut)
async def get_spec(spec_id: str, db: AsyncSession = Depends(get_db)):
    spec = await db.get(OpenApiSpec, spec_id)
    if not spec:
        raise HTTPException(404, "Spec not found")
    return spec


@router.post("/{spec_id}/sync", response_model=OpenApiSpecOut)
async def sync_spec(spec_id: str, db: AsyncSession = Depends(get_db)):
    spec = await db.get(OpenApiSpec, spec_id)
    if not spec:
        raise HTTPException(404, "Spec not found")
    try:
        content = await _fetch_spec(spec.spec_url)
        spec.spec_content = content
        spec.last_synced_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(spec)
        return spec
    except Exception as e:
        raise HTTPException(422, f"Sync failed: {e}")


@router.get("/{spec_id}/endpoints", response_model=list[OpenApiEndpoint])
async def get_endpoints(spec_id: str, db: AsyncSession = Depends(get_db)):
    spec = await db.get(OpenApiSpec, spec_id)
    if not spec or not spec.spec_content:
        raise HTTPException(404, "Spec not found or not synced")
    return _parse_endpoints(spec.spec_content)


@router.delete("/{spec_id}", status_code=204)
async def delete_spec(spec_id: str, db: AsyncSession = Depends(get_db)):
    spec = await db.get(OpenApiSpec, spec_id)
    if not spec:
        raise HTTPException(404, "Spec not found")
    refs = await db.execute(select(AgentTool).where(AgentTool.source_id == spec_id).limit(1))
    if refs.scalar_one_or_none():
        raise HTTPException(409, "Spec is referenced by agent tools")
    await db.delete(spec)
    await db.commit()
