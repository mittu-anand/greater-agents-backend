"""
Background health monitor — polls agent containers every 30s via SSH.

For each agent with status="running" and a server_host set:
  1. SSH into the server
  2. Check if the container is running (docker ps)
  3. Hit the /health endpoint
  4. Update agent.status in DB if it changed
"""

import asyncio
import logging
import os
from datetime import datetime, timezone

log = logging.getLogger("health_monitor")

POLL_INTERVAL = int(os.getenv("HEALTH_POLL_INTERVAL", "30"))  # seconds


async def _check_agent(agent_id: str, container_name: str, agent_url: str,
                        host: str, ssh_port: int, ssh_user: str, private_key: str) -> str:
    """Returns the real status: 'running' | 'error' | 'stopped'"""
    from app.services.ssh_deploy import _ssh_connect, _exec_quiet, SSHDeployError
    try:
        loop = asyncio.get_event_loop()

        def check():
            client = _ssh_connect(host, ssh_port, ssh_user, private_key)
            try:
                # Check container is running
                code, out = _exec_quiet(
                    client,
                    f"docker ps --filter name={container_name} --filter status=running --format '{{{{.Names}}}}' 2>/dev/null",
                    timeout=10,
                )
                if code != 0 or container_name not in out:
                    return "stopped"

                # Hit health endpoint
                port = agent_url.split(":")[-1] if ":" in agent_url else "8001"
                hcode, hout = _exec_quiet(
                    client,
                    f"curl -sf --max-time 3 http://localhost:{port}/health 2>/dev/null && echo OK || echo FAIL",
                    timeout=8,
                )
                if "OK" in hout:
                    return "running"
                return "error"
            finally:
                client.close()

        return await loop.run_in_executor(None, check)
    except Exception as e:
        log.debug("Health check failed for %s: %s", agent_id, e)
        return "error"


async def run_health_monitor():
    """Background task — runs forever, polling agent health every POLL_INTERVAL seconds."""
    from app.database import AsyncSessionLocal
    from app.models.orm import Agent, Server, Credential
    from sqlalchemy import select

    log.info("Health monitor started (interval: %ds)", POLL_INTERVAL)

    while True:
        await asyncio.sleep(POLL_INTERVAL)
        try:
            async with AsyncSessionLocal() as db:
                # Get all agents that should be running
                result = await db.execute(
                    select(Agent).where(
                        Agent.status.in_(["running", "error"]),
                        Agent.server_host != "",
                        Agent.farm_id != None,
                    )
                )
                agents = result.scalars().all()

                if not agents:
                    continue

                log.debug("Checking health of %d agents", len(agents))

                for agent in agents:
                    if not agent.server_host or not agent.farm_id:
                        continue

                    # Get server + SSH key
                    srv_result = await db.execute(
                        select(Server)
                        .where(Server.farm_id == agent.farm_id, Server.maintenance == False)
                        .limit(1)
                    )
                    server = srv_result.scalar_one_or_none()
                    if not server:
                        continue

                    private_key = ""
                    if server.ssh_credential_id:
                        cred = await db.get(Credential, server.ssh_credential_id)
                        if cred:
                            private_key = cred.secret

                    container_name = f"agent-{agent.id[:8]}"
                    real_status = await _check_agent(
                        agent_id=agent.id,
                        container_name=container_name,
                        agent_url=agent.server_host,
                        host=server.host,
                        ssh_port=server.port,
                        ssh_user=server.ssh_user,
                        private_key=private_key,
                    )

                    if real_status != agent.status:
                        log.info(
                            "Agent %s (%s) status changed: %s → %s",
                            agent.id[:8], agent.name, agent.status, real_status
                        )
                        agent.status = real_status
                        await db.commit()

        except Exception as e:
            log.warning("Health monitor cycle failed: %s", e)
