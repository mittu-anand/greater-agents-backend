"""
SSH-based Docker deployment for agents.

Full automated flow (no manual steps):
  1. SSH into the target server
  2. Check Docker is installed
  3. git clone (or git pull) the agent service source onto the server
  4. docker build the image on the server
  5. docker run with agent config injected as env vars
  6. Health-check the container until it responds

Every step streams progress lines via an async generator so the caller
can forward them to a WebSocket in real-time.
"""

import asyncio
import io
import logging
import re
import shlex
import os
from typing import AsyncGenerator, Callable

from app.config import settings

log = logging.getLogger("ssh_deploy")

AGENT_REPO_URL    = settings.AGENT_REPO_URL
AGENT_REPO_BRANCH = settings.AGENT_REPO_BRANCH
AGENT_IMAGE_TAG   = os.getenv("AGENT_IMAGE_TAG", "greater-agents/agent-service:latest")
PORT_START        = settings.AGENT_PORT_START
PORT_END          = settings.AGENT_PORT_END
HEALTH_TIMEOUT    = settings.AGENT_HEALTH_TIMEOUT


class SSHDeployError(Exception):
    pass


# ── Paramiko helpers ──────────────────────────────────────────────────────────

def _get_paramiko():
    try:
        import paramiko
        return paramiko
    except ImportError:
        raise SSHDeployError("paramiko not installed — run: pip install paramiko")


def _ssh_connect(host: str, port: int, user: str, private_key_pem: str):
    paramiko = _get_paramiko()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    pkey = None
    if private_key_pem.strip():
        key_file = io.StringIO(private_key_pem.strip())
        for key_cls in (paramiko.RSAKey, paramiko.Ed25519Key, paramiko.ECDSAKey):
            try:
                key_file.seek(0)
                pkey = key_cls.from_private_key(key_file)
                break
            except Exception:
                continue
        if pkey is None:
            raise SSHDeployError(
                "Could not parse SSH private key. "
                "Make sure the credential secret contains a valid PEM private key."
            )

    client.connect(
        hostname=host, port=port, username=user, pkey=pkey,
        timeout=15, banner_timeout=15, auth_timeout=15,
    )
    return client


def _exec_stream(client, cmd: str, emit: Callable[[str], None], timeout: int = 600) -> int:
    """
    Execute cmd on the remote host, calling emit() for every output line.
    Returns the exit code.
    """
    transport = client.get_transport()
    channel = transport.open_session()
    channel.set_combine_stderr(True)   # merge stdout+stderr so we see docker build output
    channel.settimeout(timeout)
    channel.exec_command(cmd)

    buf = b""
    while True:
        if channel.recv_ready():
            chunk = channel.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                emit(line.decode(errors="replace").rstrip())
        elif channel.exit_status_ready():
            # Drain any remaining output
            while channel.recv_ready():
                chunk = channel.recv(4096)
                buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                emit(line.decode(errors="replace").rstrip())
            if buf:
                emit(buf.decode(errors="replace").rstrip())
            break
        else:
            import time; time.sleep(0.05)

    return channel.recv_exit_status()


def _exec_quiet(client, cmd: str, timeout: int = 30) -> tuple[int, str]:
    """Run a command silently, return (exit_code, combined_output)."""
    _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode(errors="replace").strip()
    err = stderr.read().decode(errors="replace").strip()
    code = stdout.channel.recv_exit_status()
    return code, (out or err)


def _find_free_port(client, start: int, end: int) -> int:
    _, out = _exec_quiet(client, "ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null", timeout=10)
    used: set[int] = {int(m.group(1)) for m in re.finditer(r":(\d{4,5})\s", out)}
    for p in range(start, end + 1):
        if p not in used:
            return p
    raise SSHDeployError(f"No free port in range {start}-{end}")


# ── Core streaming deploy ─────────────────────────────────────────────────────

def _deploy_sync(
    host: str,
    ssh_port: int,
    ssh_user: str,
    private_key_pem: str,
    agent_id: str,
    agent_name: str,
    system_prompt: str,
    llm: str,
    api_key: str,
    temperature: float,
    mcp_urls: list[str],
    emit: Callable[[str, str], None],
) -> dict:
    """
    Full blocking deploy. emit(stage, message) is called for every progress line.
    stages: "info" | "cmd" | "log" | "success" | "error"
    """

    def info(msg: str):  emit("info",    msg)
    def cmd(msg: str):   emit("cmd",     msg)
    def log_line(msg: str): emit("log",  msg)
    def ok(msg: str):    emit("success", msg)

    client = _ssh_connect(host, ssh_port, ssh_user, private_key_pem)
    try:
        # ── Step 1: verify Docker ─────────────────────────────────────────────
        info(f"Connected to {ssh_user}@{host}:{ssh_port}")
        code, docker_ver = _exec_quiet(client, "docker version --format '{{.Server.Version}}'")
        if code != 0:
            raise SSHDeployError(
                f"Docker is not running on {host}. "
                "Install Docker: https://docs.docker.com/engine/install/"
            )
        info(f"Docker {docker_ver} detected")

        # ── Step 2: prepare source directory ─────────────────────────────────
        src_dir = f"/opt/greater-agents/agent-service"
        info(f"Preparing source at {src_dir}")
        cmd(f"mkdir -p {src_dir}")
        _exec_quiet(client, f"mkdir -p {src_dir}")

        # Check if git repo already exists there
        code, _ = _exec_quiet(client, f"test -d {src_dir}/.git && echo yes || echo no")
        repo_exists = _.strip() == "yes"

        if repo_exists:
            info("Updating existing source (git pull)…")
            cmd(f"cd {src_dir} && git pull origin {AGENT_REPO_BRANCH}")
            code = _exec_stream(
                client,
                f"cd {src_dir} && git pull origin {shlex.quote(AGENT_REPO_BRANCH)} 2>&1",
                log_line,
            )
            if code != 0:
                info("git pull failed — wiping and re-cloning…")
                _exec_quiet(client, f"rm -rf {shlex.quote(src_dir)}")
                repo_exists = False

        if not repo_exists:
            info(f"Cloning {AGENT_REPO_URL} …")
            cmd(f"git clone {AGENT_REPO_URL} {src_dir}")
            # Always wipe first to avoid "already exists" errors
            _exec_quiet(client, f"rm -rf {shlex.quote(src_dir)}")
            code = _exec_stream(
                client,
                f"git clone {shlex.quote(AGENT_REPO_URL)} {shlex.quote(src_dir)} 2>&1",
                log_line,
            )
            if code != 0:
                raise SSHDeployError(
                    f"git clone failed. Make sure AGENT_REPO_URL is correct and the server has internet access.\n"
                    f"Current value: {AGENT_REPO_URL}"
                )

        # ── Step 3: docker build ──────────────────────────────────────────────
        container_name = f"agent-{agent_id[:8]}"
        image_tag = f"agent-{agent_id[:8]}:latest"

        info(f"Building Docker image {image_tag} …")
        cmd(f"docker build -t {image_tag} {src_dir}")
        code = _exec_stream(
            client,
            f"docker build --no-cache -t {shlex.quote(image_tag)} {shlex.quote(src_dir)} 2>&1",
            log_line,
            timeout=600,
        )
        if code != 0:
            raise SSHDeployError("docker build failed — check the Dockerfile and build output above")
        ok(f"Image {image_tag} built successfully")

        # ── Step 4: stop any existing container ───────────────────────────────
        info(f"Stopping existing container {container_name} (if any)…")
        _exec_quiet(client, f"docker stop {container_name} 2>/dev/null; docker rm {container_name} 2>/dev/null")

        # ── Step 5: find free port ────────────────────────────────────────────
        host_port = _find_free_port(client, PORT_START, PORT_END)
        info(f"Allocated port {host_port} on {host}")

        # ── Step 6: docker run ────────────────────────────────────────────────
        env_vars = {
            "AGENT_ID":          agent_id,
            "AGENT_NAME":        agent_name,
            "SYSTEM_PROMPT":     system_prompt,
            "AGENT_LLM":         llm,
            "AGENT_API_KEY":     api_key,
            "AGENT_TEMPERATURE": str(temperature),
            "PORT":              "8001",
        }
        # Inject MCP server URLs — comma-separated list, agent service reads them on startup
        if mcp_urls:
            env_vars["MCP_SERVER_URLS"] = ",".join(mcp_urls)
        env_flags = " ".join(
            f"-e {shlex.quote(k + '=' + v)}"
            for k, v in env_vars.items()
        )
        run_cmd = (
            f"docker run -d --restart unless-stopped "
            f"--name {shlex.quote(container_name)} "
            f"-p {host_port}:8001 "
            f"{env_flags} "
            f"{shlex.quote(image_tag)}"
        )
        info(f"Starting container {container_name} on port {host_port}…")
        cmd(run_cmd)
        code, container_id = _exec_quiet(client, run_cmd)
        if code != 0:
            raise SSHDeployError(f"docker run failed: {container_id}")

        container_id = container_id.strip()[:12]
        ok(f"Container {container_id} started")

        # ── Step 7: health check ──────────────────────────────────────────────
        info(f"Waiting for agent to become healthy at http://{host}:{host_port}/health …")
        import time
        deadline = time.monotonic() + HEALTH_TIMEOUT
        healthy = False
        while time.monotonic() < deadline:
            hcode, hout = _exec_quiet(
                client,
                f"curl -sf http://localhost:{host_port}/health 2>/dev/null && echo OK || echo WAIT",
                timeout=5,
            )
            if "OK" in hout:
                healthy = True
                break
            time.sleep(3)
            info("  still starting…")

        if not healthy:
            # Get container logs for diagnosis
            _, logs = _exec_quiet(client, f"docker logs --tail 30 {container_name} 2>&1")
            raise SSHDeployError(
                f"Agent did not become healthy within {HEALTH_TIMEOUT}s.\n"
                f"Container logs:\n{logs}"
            )

        ok(f"Agent is healthy at http://{host}:{host_port}")

        return {
            "container_id": container_id,
            "container_name": container_name,
            "host_port": host_port,
            "agent_url": f"http://{host}:{host_port}",
            "image_tag": image_tag,
        }

    finally:
        client.close()


def _stop_sync(
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str, agent_id: str,
) -> None:
    client = _ssh_connect(host, ssh_port, ssh_user, private_key_pem)
    try:
        name = f"agent-{agent_id[:8]}"
        _exec_quiet(client, f"docker stop {name} 2>/dev/null; docker rm {name} 2>/dev/null")
        log.info("Stopped container %s on %s", name, host)
    finally:
        client.close()


def _test_sync(host: str, ssh_port: int, ssh_user: str, private_key_pem: str) -> dict:
    import time
    t0 = time.monotonic()
    client = _ssh_connect(host, ssh_port, ssh_user, private_key_pem)
    latency_ms = int((time.monotonic() - t0) * 1000)
    try:
        code, docker_ver = _exec_quiet(client, "docker version --format '{{.Server.Version}}'")
        if code != 0:
            raise SSHDeployError(f"Docker not available: {docker_ver}")
        _, disk_out = _exec_quiet(client, "df -BG / | tail -1 | awk '{print $4}'")
        disk_free_gb = float(disk_out.replace("G", "").strip() or "0")
        return {"latency_ms": latency_ms, "docker_version": docker_ver.strip(), "disk_free_gb": disk_free_gb}
    finally:
        client.close()


# ── Async streaming deploy ────────────────────────────────────────────────────

async def deploy_agent_streaming(
    host: str,
    ssh_port: int,
    ssh_user: str,
    private_key_pem: str,
    agent_id: str,
    agent_name: str,
    system_prompt: str,
    llm: str,
    api_key: str,
    temperature: float,
    mcp_urls: list[str] | None = None,
) -> AsyncGenerator[dict, None]:
    """
    Async generator that yields progress dicts:
      {"stage": "info"|"cmd"|"log"|"success"|"error", "message": str}
    Final success event also includes "result": {...deploy result...}
    """
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_event_loop()
    result_holder: list[dict] = []
    error_holder:  list[str]  = []

    def emit(stage: str, message: str):
        loop.call_soon_threadsafe(queue.put_nowait, {"stage": stage, "message": message})

    def run():
        try:
            result = _deploy_sync(
                host=host, ssh_port=ssh_port, ssh_user=ssh_user,
                private_key_pem=private_key_pem,
                agent_id=agent_id, agent_name=agent_name,
                system_prompt=system_prompt, llm=llm,
                api_key=api_key, temperature=temperature,
                mcp_urls=mcp_urls or [],
                emit=emit,
            )
            result_holder.append(result)
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"stage": "done", "message": "Deploy complete", "result": result},
            )
        except SSHDeployError as e:
            error_holder.append(str(e))
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"stage": "error", "message": str(e)},
            )
        except Exception as e:
            error_holder.append(str(e))
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"stage": "error", "message": f"Unexpected error: {e}"},
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)  # sentinel

    # Run blocking SSH work in a thread pool
    loop.run_in_executor(None, run)

    while True:
        event = await queue.get()
        if event is None:
            break
        yield event


async def stop_agent_docker(
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str, agent_id: str,
) -> None:
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _stop_sync, host, ssh_port, ssh_user, private_key_pem, agent_id)


async def test_server_ssh(
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str,
) -> dict:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _test_sync, host, ssh_port, ssh_user, private_key_pem)
