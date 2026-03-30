import asyncio
import json
import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import httpx
from app.database import get_db
from app.models.orm import (
    Agent, AgentTool, AgentRun, AgentLog,
    LLM, AgentSkill, AgentSkillAssignment,
    Farm, Credential, Server,
)
from app.schemas import (
    AgentCreate, AgentOut, AgentRunOut, LogLineOut,
    AgentAssign, AgentSkillOut, SkillApply,
)
from app.services.ssh_deploy import deploy_agent_streaming, stop_agent_docker, stop_agent_streaming, SSHDeployError

router = APIRouter(tags=["agents"])
ws_deploy_router = APIRouter(tags=["websocket"])  # registered without /api prefix
log = logging.getLogger("agents")


# ── List / CRUD ───────────────────────────────────────────────────────────────

@router.get("/agents", response_model=list[AgentOut])
async def list_all_agents(
    farm_id: str | None = Query(None),
    status: str | None = Query(None),
    unassigned: bool = Query(False),
    toolkit: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(Agent)
    if farm_id:
        q = q.where(Agent.farm_id == farm_id)
    if unassigned:
        q = q.where(Agent.farm_id == None)
    if status:
        q = q.where(Agent.status == status)
    if toolkit:
        q = q.where(Agent.toolkit == toolkit)
    if search:
        q = q.where(Agent.name.ilike(f"%{search}%"))
    result = await db.execute(q.order_by(Agent.deployed_at.desc()))
    agents = result.scalars().all()
    for a in agents:
        await db.refresh(a, ["tools"])
    return agents


@router.get("/farms/{farm_id}/agents", response_model=list[AgentOut])
async def list_farm_agents(farm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Agent).where(Agent.farm_id == farm_id).order_by(Agent.deployed_at.desc())
    )
    agents = result.scalars().all()
    for a in agents:
        await db.refresh(a, ["tools"])
    return agents


@router.post("/agents", response_model=AgentOut, status_code=201)
async def create_agent(body: AgentCreate, db: AsyncSession = Depends(get_db)):
    llm = await db.get(LLM, body.model_id) if body.model_id else None
    status = "stopped" if body.farm_id else "draft"
    agent = Agent(
        farm_id=body.farm_id, name=body.name, description=body.description,
        toolkit=body.toolkit, model_id=body.model_id,
        model_name=llm.model_name if llm else "",
        provider=llm.provider if llm else "",
        system_prompt=body.system_prompt, purpose_tag=body.purpose_tag,
        trigger_type=body.trigger_type, trigger_config=body.trigger_config,
        temperature=body.temperature, status=status,
        assigned_at=datetime.now(timezone.utc) if body.farm_id else None,
    )
    db.add(agent)
    await db.flush()
    for t in body.tools:
        # Wizard sends {tool_id, tool_type, config} — map to AgentTool fields
        tool_id = t.get("tool_id", "")
        db.add(AgentTool(
            agent_id=agent.id,
            tool_type=t.get("tool_type", "mcp"),
            name=tool_id,
            display_name=t.get("display_name", tool_id),
            config=t.get("config", {}),
            source_type=t.get("source_type"),
            source_id=tool_id,
        ))
    agent.tool_count = len(body.tools)
    await db.commit()
    await db.refresh(agent, ["tools"])
    return agent


@router.get("/agents/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    await db.refresh(agent, ["tools"])
    return agent


@router.delete("/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    await db.delete(agent)
    await db.commit()


@router.patch("/agents/{agent_id}", response_model=AgentOut)
async def update_agent(agent_id: str, body: dict, db: AsyncSession = Depends(get_db)):
    """Update agent config (name, description, system_prompt, temperature, etc.)"""
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    allowed = {"name", "description", "system_prompt", "purpose_tag",
               "trigger_type", "trigger_config", "temperature", "model_id"}
    for k, v in body.items():
        if k in allowed:
            setattr(agent, k, v)
    await db.commit()
    await db.refresh(agent, ["tools"])
    return agent


@router.post("/agents/{agent_id}/assign", response_model=AgentOut)
async def assign_agent(agent_id: str, body: AgentAssign, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    agent.farm_id = body.farm_id
    agent.status = "stopped"
    agent.assigned_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(agent, ["tools"])
    return agent


@router.delete("/agents/{agent_id}/assign", response_model=AgentOut)
async def unassign_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if agent.status not in ("stopped", "draft"):
        raise HTTPException(409, "Agent must be stopped before unassigning")
    agent.farm_id = None
    agent.status = "draft"
    agent.assigned_at = None
    await db.commit()
    await db.refresh(agent, ["tools"])
    return agent


# ── Deploy helpers ────────────────────────────────────────────────────────────

async def _get_llm_api_key(agent: Agent, db: AsyncSession) -> str:
    if not agent.model_id:
        return ""
    llm = await db.get(LLM, agent.model_id)
    return llm.api_key if llm else ""


def _get_mcp_urls(agent: Agent) -> list[str]:
    """Extract MCP server URLs from agent's mcp tool configs."""
    return [
        t.config.get("url", "")
        for t in agent.tools
        if t.tool_type == "mcp" and t.config.get("url")
    ]


async def _get_farm_server(farm_id: str, db: AsyncSession) -> tuple[Server | None, str]:
    """Return (first non-maintenance server, ssh private key)."""
    result = await db.execute(
        select(Server)
        .where(Server.farm_id == farm_id, Server.maintenance == False)
        .order_by(Server.last_tested_at.desc())
        .limit(1)
    )
    server = result.scalar_one_or_none()
    if not server:
        return None, ""
    private_key = ""
    if server.ssh_credential_id:
        from app.routers.credentials import get_credential_secret
        private_key = await get_credential_secret(server.ssh_credential_id, db)
    return server, private_key


async def _run_deploy(agent_id: str, db: AsyncSession) -> dict:
    """
    Consume the streaming deploy generator to completion.
    Returns the final result dict on success, raises on error.
    Used by the plain HTTP deploy endpoint (no WS).
    """
    agent = await db.get(Agent, agent_id)
    api_key = await _get_llm_api_key(agent, db)
    server, private_key = await _get_farm_server(agent.farm_id, db)
    await db.refresh(agent, ["tools"])
    system_prompt = agent.system_prompt or f"You are {agent.name}, a helpful AI agent."

    last_error = None
    result = None
    async for event in deploy_agent_streaming(
        host=server.host, ssh_port=server.port,
        ssh_user=server.ssh_user, private_key_pem=private_key,
        agent_id=agent.id, agent_name=agent.name,
        system_prompt=system_prompt, llm=agent.model_name or "",
        api_key=api_key, temperature=agent.temperature,
        mcp_urls=_get_mcp_urls(agent),
    ):
        if event["stage"] == "done":
            result = event["result"]
        elif event["stage"] == "error":
            last_error = event["message"]

    if last_error:
        raise SSHDeployError(last_error)
    return result


# ── WebSocket streaming deploy ────────────────────────────────────────────────

@ws_deploy_router.websocket("/ws/agents/{agent_id}/deploy")
async def ws_deploy(websocket: WebSocket, agent_id: str):
    """
    Connect before calling POST /agents/{id}/deploy.
    Streams every deploy step as JSON:
      {"stage": "info"|"cmd"|"log"|"success"|"error"|"done", "message": "..."}
    Final "done" event includes "result": {container_id, agent_url, host_port}.
    """
    await websocket.accept()

    # We need our own DB session — can't use Depends inside a WS handler easily
    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        agent = await db.get(Agent, agent_id)
        if not agent:
            await websocket.send_text(json.dumps({"stage": "error", "message": "Agent not found"}))
            await websocket.close()
            return

        if not agent.farm_id:
            await websocket.send_text(json.dumps({"stage": "error", "message": "Agent has no farm assigned"}))
            await websocket.close()
            return

        server, private_key = await _get_farm_server(agent.farm_id, db)
        farm = await db.get(Farm, agent.farm_id)

        # For K8s farms, server is not required
        if farm and farm.target_type != "kubernetes" and not server:
            await websocket.send_text(json.dumps({
                "stage": "error",
                "message": "No server in this farm. Add a server with an SSH credential first.",
            }))
            await websocket.close()
            return

        api_key = await _get_llm_api_key(agent, db)
        await db.refresh(agent, ["tools"])
        system_prompt = agent.system_prompt or f"You are {agent.name}, a helpful AI agent."

        # Get farm config
        target_type      = farm.target_type      if farm else "dedicated_servers"
        deploy_strategy  = farm.deploy_strategy  if farm else "build"
        docker_image     = farm.docker_image     if farm else ""
        registry_user    = farm.registry_user    if farm else ""
        registry_token   = farm.registry_token   if farm else ""
        kubeconfig       = farm.kubeconfig       if farm else ""

        # Mark as pulling
        agent.status = "pulling"
        await db.commit()

        try:
            # ── Route to K8s or SSH deploy ────────────────────────────────────
            if target_type == "kubernetes":
                if not kubeconfig:
                    await websocket.send_text(json.dumps({
                        "stage": "error",
                        "message": "No kubeconfig set for this farm. Add it in Farm → Settings.",
                    }))
                    agent.status = "error"
                    await db.commit()
                    return
                if not docker_image:
                    await websocket.send_text(json.dumps({
                        "stage": "error",
                        "message": "Kubernetes deploy requires a Docker image. Set it in Farm → Settings.",
                    }))
                    agent.status = "error"
                    await db.commit()
                    return

                from app.services.k8s_deploy import deploy_agent_k8s_streaming
                stream = deploy_agent_k8s_streaming(
                    kubeconfig=kubeconfig,
                    agent_id=agent.id, agent_name=agent.name,
                    system_prompt=system_prompt, llm=agent.model_name or "",
                    api_key=api_key, temperature=agent.temperature,
                    docker_image=docker_image,
                    mcp_urls=_get_mcp_urls(agent),
                )
            else:
                # SSH + Docker deploy (dedicated_servers)
                stream = deploy_agent_streaming(
                    host=server.host, ssh_port=server.port,
                    ssh_user=server.ssh_user, private_key_pem=private_key,
                    agent_id=agent.id, agent_name=agent.name,
                    system_prompt=system_prompt, llm=agent.model_name or "",
                    api_key=api_key, temperature=agent.temperature,
                    mcp_urls=_get_mcp_urls(agent),
                    deploy_strategy=deploy_strategy,
                    docker_image=docker_image,
                    registry_user=registry_user,
                    registry_token=registry_token,
                )

            async for event in stream:
                try:
                    await websocket.send_text(json.dumps(event, default=str))
                except WebSocketDisconnect:
                    log.warning("WS client disconnected during deploy of %s", agent_id)
                    return

                if event["stage"] == "done":
                    result = event.get("result", {})
                    agent.status = "running"
                    agent.container_id = result.get("container_id", "")
                    agent.server_host = result.get("agent_url", "")
                    agent.deployed_at = datetime.now(timezone.utc)
                    server.container_count = (server.container_count or 0) + 1
                    server.status = "online"
                    await db.commit()
                    break  # Deploy complete — stop processing events

                elif event["stage"] == "error":
                    agent.status = "error"
                    await db.commit()

        except WebSocketDisconnect:
            log.warning("WS disconnected for agent %s", agent_id)
        except Exception as e:
            agent.status = "error"
            await db.commit()
            try:
                await websocket.send_text(json.dumps({"stage": "error", "message": str(e)}))
            except Exception:
                pass
        finally:
            try:
                await websocket.close()
            except Exception:
                pass


@ws_deploy_router.websocket("/ws/agents/{agent_id}/stop")
async def ws_stop(websocket: WebSocket, agent_id: str):
    """Stream stop progress — kills the container on the remote server."""
    await websocket.accept()
    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        agent = await db.get(Agent, agent_id)
        if not agent:
            await websocket.send_text(json.dumps({"stage": "error", "message": "Agent not found"}))
            await websocket.close(); return

        server, private_key = await _get_farm_server(agent.farm_id, db) if agent.farm_id else (None, "")
        if not server:
            await websocket.send_text(json.dumps({"stage": "error", "message": "No server found for this agent"}))
            await websocket.close(); return

        try:
            async for event in stop_agent_streaming(
                host=server.host, ssh_port=server.port,
                ssh_user=server.ssh_user, private_key_pem=private_key,
                agent_id=agent.id,
            ):
                await websocket.send_text(json.dumps(event))
                if event["stage"] in ("done", "error"):
                    if event["stage"] == "done":
                        agent.status = "stopped"
                        agent.container_id = ""
                        server.container_count = max(0, (server.container_count or 1) - 1)
                        await db.commit()
        except WebSocketDisconnect:
            pass
        except Exception as e:
            try: await websocket.send_text(json.dumps({"stage": "error", "message": str(e)}))
            except Exception: pass
        finally:
            try: await websocket.close()
            except Exception: pass


@ws_deploy_router.websocket("/ws/agents/{agent_id}/restart")
async def ws_restart(websocket: WebSocket, agent_id: str):
    """Stream restart — stop then redeploy."""
    await websocket.accept()
    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        agent = await db.get(Agent, agent_id)
        if not agent or not agent.farm_id:
            await websocket.send_text(json.dumps({"stage": "error", "message": "Agent not found or not assigned to a farm"}))
            await websocket.close(); return

        server, private_key = await _get_farm_server(agent.farm_id, db)
        if not server:
            await websocket.send_text(json.dumps({"stage": "error", "message": "No server found for this agent"}))
            await websocket.close(); return

        api_key = await _get_llm_api_key(agent, db)
        await db.refresh(agent, ["tools"])
        system_prompt = agent.system_prompt or f"You are {agent.name}, a helpful AI agent."

        # Phase 1: stop
        await websocket.send_text(json.dumps({"stage": "info", "message": "── Phase 1: Stopping current container ──"}))
        async for event in stop_agent_streaming(
            host=server.host, ssh_port=server.port,
            ssh_user=server.ssh_user, private_key_pem=private_key,
            agent_id=agent.id,
        ):
            await websocket.send_text(json.dumps(event))

        # Phase 2: redeploy
        await websocket.send_text(json.dumps({"stage": "info", "message": "── Phase 2: Redeploying ──"}))
        agent.status = "pulling"
        await db.commit()

        try:
            async for event in deploy_agent_streaming(
                host=server.host, ssh_port=server.port,
                ssh_user=server.ssh_user, private_key_pem=private_key,
                agent_id=agent.id, agent_name=agent.name,
                system_prompt=system_prompt, llm=agent.model_name or "",
                api_key=api_key, temperature=agent.temperature,
                mcp_urls=_get_mcp_urls(agent),
            ):
                await websocket.send_text(json.dumps(event))
                if event["stage"] == "done":
                    result = event["result"]
                    agent.status = "running"
                    agent.container_id = result["container_id"]
                    agent.server_host = result["agent_url"]
                    agent.deployed_at = datetime.now(timezone.utc)
                    await db.commit()
                elif event["stage"] == "error":
                    agent.status = "error"
                    await db.commit()
        except WebSocketDisconnect:
            pass
        except Exception as e:
            agent.status = "error"
            await db.commit()
            try: await websocket.send_text(json.dumps({"stage": "error", "message": str(e)}))
            except Exception: pass
        finally:
            try: await websocket.close()
            except Exception: pass


# ── HTTP deploy (fallback — no live log) ─────────────────────────────────────

@router.post("/agents/{agent_id}/deploy", status_code=202)
async def deploy_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    """
    Kicks off deploy and waits for completion.
    For live progress use the WebSocket endpoint instead.
    """
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not agent.farm_id:
        raise HTTPException(400, "Agent must be assigned to a farm before deploying")

    server, private_key = await _get_farm_server(agent.farm_id, db)
    if not server:
        raise HTTPException(400, "No available server in this farm. Add a server first.")

    api_key = await _get_llm_api_key(agent, db)
    await db.refresh(agent, ["tools"])
    system_prompt = agent.system_prompt or f"You are {agent.name}, a helpful AI agent."

    agent.status = "pulling"
    await db.commit()

    last_error = None
    result = None
    try:
        async for event in deploy_agent_streaming(
            host=server.host, ssh_port=server.port,
            ssh_user=server.ssh_user, private_key_pem=private_key,
            agent_id=agent.id, agent_name=agent.name,
            system_prompt=system_prompt, llm=agent.model_name or "",
            api_key=api_key, temperature=agent.temperature,
        ):
            if event["stage"] == "done":
                result = event["result"]
            elif event["stage"] == "error":
                last_error = event["message"]
    except Exception as e:
        last_error = str(e)

    if last_error:
        agent.status = "error"
        await db.commit()
        raise HTTPException(503, last_error)

    agent.status = "running"
    agent.container_id = result["container_id"]
    agent.server_host = result["agent_url"]
    agent.deployed_at = datetime.now(timezone.utc)
    server.container_count = (server.container_count or 0) + 1
    server.status = "online"
    await db.commit()
    return {"status": "running", **result}


@router.post("/agents/{agent_id}/stop", status_code=202)
async def stop_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")

    if agent.farm_id:
        server, private_key = await _get_farm_server(agent.farm_id, db)
        if server and agent.container_id:
            try:
                await stop_agent_docker(
                    host=server.host, ssh_port=server.port,
                    ssh_user=server.ssh_user, private_key_pem=private_key,
                    agent_id=agent.id,
                )
                server.container_count = max(0, (server.container_count or 1) - 1)
            except Exception as e:
                log.warning("Stop container failed (marking stopped anyway): %s", e)

    agent.status = "stopped"
    agent.container_id = ""
    await db.commit()
    return {"status": "stopped"}


@router.post("/agents/{agent_id}/restart", status_code=202)
async def restart_agent(agent_id: str, db: AsyncSession = Depends(get_db)):
    """Stop then re-deploy. For live progress use the WS deploy endpoint."""
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not agent.farm_id:
        raise HTTPException(400, "Agent must be assigned to a farm")

    server, private_key = await _get_farm_server(agent.farm_id, db)
    if not server:
        raise HTTPException(400, "No available server in this farm")

    # Stop existing container first
    if agent.container_id:
        try:
            await stop_agent_docker(
                host=server.host, ssh_port=server.port,
                ssh_user=server.ssh_user, private_key_pem=private_key,
                agent_id=agent.id,
            )
        except Exception as e:
            log.warning("Stop before restart failed: %s", e)

    api_key = await _get_llm_api_key(agent, db)
    await db.refresh(agent, ["tools"])
    system_prompt = agent.system_prompt or f"You are {agent.name}, a helpful AI agent."
    agent.status = "pulling"
    await db.commit()

    last_error = None
    result = None
    try:
        async for event in deploy_agent_streaming(
            host=server.host, ssh_port=server.port,
            ssh_user=server.ssh_user, private_key_pem=private_key,
            agent_id=agent.id, agent_name=agent.name,
            system_prompt=system_prompt, llm=agent.model_name or "",
            api_key=api_key, temperature=agent.temperature,
            mcp_urls=_get_mcp_urls(agent),
        ):
            if event["stage"] == "done":
                result = event["result"]
            elif event["stage"] == "error":
                last_error = event["message"]
    except Exception as e:
        last_error = str(e)

    if last_error:
        agent.status = "error"
        await db.commit()
        raise HTTPException(503, last_error)

    agent.status = "running"
    agent.container_id = result["container_id"]
    agent.server_host = result["agent_url"]
    agent.deployed_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "running", "agent_url": result["agent_url"]}


# ── Runs / Logs ───────────────────────────────────────────────────────────────

@router.get("/agents/{agent_id}/runs", response_model=list[AgentRunOut])
async def list_runs(agent_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(AgentRun).where(AgentRun.agent_id == agent_id).order_by(AgentRun.started_at.desc())
    )
    return result.scalars().all()


@router.post("/agents/{agent_id}/runs", status_code=201)
async def create_run(agent_id: str, body: dict, db: AsyncSession = Depends(get_db)):
    """Called by the agent service after each run completes."""
    from datetime import datetime, timezone
    run = AgentRun(
        agent_id=agent_id,
        trigger_type=body.get("trigger_type", "manual"),
        status=body.get("status", "completed"),
        output=body.get("output", {}),
        started_at=datetime.fromisoformat(body["started_at"]) if "started_at" in body else datetime.now(timezone.utc),
        ended_at=datetime.fromisoformat(body["ended_at"]) if "ended_at" in body else datetime.now(timezone.utc),
    )
    db.add(run)
    await db.commit()
    return {"id": run.id}


@router.get("/agents/{agent_id}/logs", response_model=list[LogLineOut])
async def list_logs(agent_id: str, limit: int = Query(500, le=1000), db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(AgentLog).where(AgentLog.agent_id == agent_id)
        .order_by(AgentLog.ts.desc()).limit(limit)
    )
    return list(reversed(result.scalars().all()))


@router.get("/agents/{agent_id}/docker-logs")
async def get_docker_logs(
    agent_id: str,
    lines: int = Query(200, le=1000),
    db: AsyncSession = Depends(get_db),
):
    """Fetch live Docker container logs via SSH."""
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not agent.farm_id or not agent.container_id:
        return {"logs": [], "error": "Agent not deployed"}

    server, private_key = await _get_farm_server(agent.farm_id, db)
    if not server:
        return {"logs": [], "error": "No server found"}

    container_name = f"agent-{agent_id[:8]}"

    def fetch_logs():
        from app.services.ssh_deploy import _ssh_connect, _exec_quiet
        try:
            client = _ssh_connect(server.host, server.port, server.ssh_user, private_key)
            try:
                _, out = _exec_quiet(
                    client,
                    f"docker logs --tail {lines} --timestamps {container_name} 2>&1",
                    timeout=15,
                )
                return out
            finally:
                client.close()
        except Exception as e:
            return f"Error fetching logs: {e}"

    import asyncio
    loop = asyncio.get_event_loop()
    raw = await loop.run_in_executor(None, fetch_logs)

    # Parse docker log lines into structured format
    log_lines = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        # Docker timestamps format: 2024-01-01T00:00:00.000000000Z message
        parts = line.split(" ", 1)
        if len(parts) == 2 and "T" in parts[0]:
            ts, msg = parts
            level = "error" if "ERROR" in msg or "error" in msg else \
                    "warn"  if "WARN"  in msg or "warning" in msg else "info"
            log_lines.append({"ts": ts, "level": level, "message": msg})
        else:
            log_lines.append({"ts": "", "level": "info", "message": line})

    return {"logs": log_lines, "container": container_name}


@router.get("/agents/{agent_id}/service-status")
async def get_agent_service_status(agent_id: str, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not agent.server_host:
        return {"agent_id": agent_id, "status": agent.status, "agent_url": None}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{agent.server_host}/health")
            return {"agent_id": agent_id, "status": "running", "agent_url": agent.server_host, **resp.json()}
    except Exception:
        return {"agent_id": agent_id, "status": "unreachable", "agent_url": agent.server_host}


# ── Skills ────────────────────────────────────────────────────────────────────

@router.get("/agents/{agent_id}/skills", response_model=list[AgentSkillOut])
async def get_agent_skills(agent_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(AgentSkill).join(AgentSkillAssignment).where(AgentSkillAssignment.agent_id == agent_id)
    )
    return result.scalars().all()


@router.post("/agents/{agent_id}/skills/{skill_id}", response_model=AgentOut)
async def apply_skill(agent_id: str, skill_id: str, body: SkillApply, db: AsyncSession = Depends(get_db)):
    agent = await db.get(Agent, agent_id)
    skill = await db.get(AgentSkill, skill_id)
    if not agent or not skill:
        raise HTTPException(404, "Agent or skill not found")
    separator = f"\n\n--- skill: {skill.name} ---\n"
    agent.system_prompt = (agent.system_prompt or "") + separator + skill.system_prompt_fragment
    for t in (skill.tools or []):
        db.add(AgentTool(
            agent_id=agent.id,
            tool_type=t.get("source_type", "function"),
            name=t.get("source_id", ""),
            display_name=t.get("source_id", ""),
            config={},
            source_type=t.get("source_type"),
            source_id=t.get("source_id"),
        ))
    agent.tool_count = (agent.tool_count or 0) + len(skill.tools or [])
    db.add(AgentSkillAssignment(agent_id=agent_id, skill_id=skill_id, config_override=body.config_override))
    await db.commit()
    await db.refresh(agent, ["tools"])
    return agent


@router.delete("/agents/{agent_id}/skills/{skill_id}", response_model=AgentOut)
async def remove_skill(agent_id: str, skill_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(AgentSkillAssignment).where(
            AgentSkillAssignment.agent_id == agent_id,
            AgentSkillAssignment.skill_id == skill_id,
        )
    )
    assignment = result.scalar_one_or_none()
    if not assignment:
        raise HTTPException(404, "Skill assignment not found")
    tools_result = await db.execute(
        select(AgentTool).where(AgentTool.agent_id == agent_id, AgentTool.source_id == skill_id)
    )
    for t in tools_result.scalars().all():
        await db.delete(t)
    await db.delete(assignment)
    await db.commit()
    agent = await db.get(Agent, agent_id)
    await db.refresh(agent, ["tools"])
    return agent
