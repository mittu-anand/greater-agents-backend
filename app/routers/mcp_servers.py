import time
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import McpServer, AgentTool
from app.schemas import McpServerCreate, McpServerUpdate, McpServerOut, McpHealthResult

router = APIRouter(prefix="/mcp-servers", tags=["mcp-servers"])


@router.get("", response_model=list[McpServerOut])
async def list_mcp_servers(
    category: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(McpServer)
    if search:
        q = q.where(McpServer.display_name.ilike(f"%{search}%"))
    result = await db.execute(q)
    servers = result.scalars().all()
    if category:
        servers = [s for s in servers if category in (s.categories or [])]
    return servers


@router.post("", response_model=McpServerOut, status_code=201)
async def create_mcp_server(body: McpServerCreate, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(McpServer).where(McpServer.name == body.name))
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"MCP server '{body.name}' already exists")
    server = McpServer(**body.model_dump())
    db.add(server)
    await db.commit()
    await db.refresh(server)
    return server


@router.get("/{mcp_id}", response_model=McpServerOut)
async def get_mcp_server(mcp_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(McpServer, mcp_id)
    if not server:
        raise HTTPException(404, "MCP server not found")
    return server


@router.patch("/{mcp_id}", response_model=McpServerOut)
async def update_mcp_server(mcp_id: str, body: McpServerUpdate, db: AsyncSession = Depends(get_db)):
    server = await db.get(McpServer, mcp_id)
    if not server:
        raise HTTPException(404, "MCP server not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(server, k, v)
    await db.commit()
    await db.refresh(server)
    return server


@router.delete("/{mcp_id}", status_code=204)
async def delete_mcp_server(mcp_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(McpServer, mcp_id)
    if not server:
        raise HTTPException(404, "MCP server not found")
    refs = await db.execute(select(AgentTool).where(AgentTool.source_id == mcp_id).limit(1))
    if refs.scalar_one_or_none():
        raise HTTPException(409, "MCP server is referenced by agent tools")
    await db.delete(server)
    await db.commit()


@router.post("/{mcp_id}/health-check", response_model=McpHealthResult)
async def health_check(mcp_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(McpServer, mcp_id)
    if not server:
        raise HTTPException(404, "MCP server not found")
    start = time.monotonic()
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(server.url, json={"jsonrpc": "2.0", "method": "tools/list", "id": 1})
            latency = (time.monotonic() - start) * 1000
            data = resp.json()
            tools = data.get("result", {}).get("tools", [])
            server.health_status = "healthy"
            server.last_checked_at = datetime.now(timezone.utc)
            await db.commit()
            return McpHealthResult(healthy=True, tool_count=len(tools), latency_ms=latency, tools=tools)
    except Exception as e:
        server.health_status = "unhealthy"
        server.last_checked_at = datetime.now(timezone.utc)
        await db.commit()
        return McpHealthResult(healthy=False, tool_count=0, latency_ms=0, tools=[], error=str(e))


@router.get("/{mcp_id}/tools")
async def get_mcp_tools(mcp_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(McpServer, mcp_id)
    if not server:
        raise HTTPException(404, "MCP server not found")
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(server.url, json={"jsonrpc": "2.0", "method": "tools/list", "id": 1})
            return resp.json().get("result", {}).get("tools", [])
    except Exception as e:
        raise HTTPException(502, f"Could not reach MCP server: {e}")
