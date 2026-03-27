from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.orm import Server, Credential
from app.schemas import ServerCreate, ServerMaintenancePatch, ServerOut, ServerTestResult
from app.services.ssh_deploy import test_server_ssh, SSHDeployError

router = APIRouter(tags=["servers"])


@router.get("/farms/{farm_id}/servers", response_model=list[ServerOut])
async def list_servers(farm_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Server).where(Server.farm_id == farm_id))
    return result.scalars().all()


@router.post("/farms/{farm_id}/servers", response_model=ServerOut, status_code=201)
async def create_server(farm_id: str, body: ServerCreate, db: AsyncSession = Depends(get_db)):
    server = Server(
        farm_id=farm_id,
        host=body.host,
        port=body.port,
        ssh_user=body.ssh_user,
        conn_type=body.conn_type,
        ssh_credential_id=body.ssh_credential_id,
        labels=body.labels,
    )
    db.add(server)
    await db.commit()
    await db.refresh(server)
    return server


@router.post("/servers/{server_id}/test", response_model=ServerTestResult)
async def test_server(server_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(Server, server_id)
    if not server:
        raise HTTPException(404, "Server not found")

    private_key = ""
    if server.ssh_credential_id:
        cred = await db.get(Credential, server.ssh_credential_id)
        if cred:
            private_key = cred.secret

    try:
        result = await test_server_ssh(
            host=server.host,
            ssh_port=server.port,
            ssh_user=server.ssh_user,
            private_key_pem=private_key,
        )
        server.status = "online"
        server.last_tested_at = datetime.now(timezone.utc)
        await db.commit()
        return ServerTestResult(**result)
    except SSHDeployError as e:
        server.status = "offline"
        server.last_tested_at = datetime.now(timezone.utc)
        await db.commit()
        raise HTTPException(503, detail=str(e))
    except Exception as e:
        server.status = "offline"
        server.last_tested_at = datetime.now(timezone.utc)
        await db.commit()
        raise HTTPException(502, detail=f"Connection failed: {str(e)}")


@router.patch("/servers/{server_id}/maintenance", response_model=ServerOut)
async def set_maintenance(server_id: str, body: ServerMaintenancePatch, db: AsyncSession = Depends(get_db)):
    server = await db.get(Server, server_id)
    if not server:
        raise HTTPException(404, "Server not found")
    server.maintenance = body.maintenance
    server.status = "maintenance" if body.maintenance else "online"
    await db.commit()
    await db.refresh(server)
    return server


@router.delete("/servers/{server_id}", status_code=204)
async def delete_server(server_id: str, db: AsyncSession = Depends(get_db)):
    server = await db.get(Server, server_id)
    if not server:
        raise HTTPException(404, "Server not found")
    await db.delete(server)
    await db.commit()
