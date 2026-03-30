"""
SSH-based Docker deployment for agents.

Full automated flow:
  0. Pre-flight: verify/fix environment (git, unzip, docker, clean state)
  1. Download source (wget zip preferred, git clone fallback)
  2. docker build
  3. docker run with agent config as env vars
  4. Health check
  5. Cleanup on any failure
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
            raise SSHDeployError("Could not parse SSH private key. Check the credential secret contains a valid PEM key.")
    client.connect(hostname=host, port=port, username=user, pkey=pkey,
                   timeout=15, banner_timeout=15, auth_timeout=15)
    return client


def _exec_stream(client, cmd: str, emit: Callable[[str], None], timeout: int = 600) -> int:
    transport = client.get_transport()
    channel = transport.open_session()
    channel.set_combine_stderr(True)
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
            while channel.recv_ready():
                buf += channel.recv(4096)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                emit(line.decode(errors="replace").rstrip())
            if buf:
                emit(buf.decode(errors="replace").rstrip())
            break
        else:
            import time; time.sleep(0.05)
    return channel.recv_exit_status()


def _exec_quiet(client, cmd: str, timeout: int = 60) -> tuple[int, str]:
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


# ── Pre-flight checks ─────────────────────────────────────────────────────────

def _preflight(client, emit: Callable[[str, str], None]) -> None:
    """
    Ensure the server environment is ready:
    - Docker running
    - git working (upgrade if broken)
    - unzip installed
    - curl installed
    - Clean any stale deploy artifacts
    """
    def info(m): emit("info", m)
    def ok(m):   emit("success", m)

    # 1. Docker
    code, ver = _exec_quiet(client, "docker version --format '{{.Server.Version}}'")
    if code != 0:
        raise SSHDeployError("Docker is not running. Install Docker: https://docs.docker.com/engine/install/")
    ok(f"Docker {ver} detected")

    # 2. Test git with a simple command (not clone)
    code, git_ver = _exec_quiet(client, "git --version 2>&1")
    git_ok = code == 0 and "git version" in git_ver

    if not git_ok:
        info("git not found — installing…")
        _exec_quiet(client, "apt-get update -qq && apt-get install -y git 2>/dev/null", timeout=120)
        code, git_ver = _exec_quiet(client, "git --version 2>&1")
        git_ok = code == 0

    if git_ok:
        # Test if git can actually init (catches the refs backend bug)
        test_dir = "/tmp/ga-git-test"
        code, out = _exec_quiet(client, f"rm -rf {test_dir} && mkdir {test_dir} && git init {test_dir} 2>&1 && rm -rf {test_dir}")
        if code != 0 or "BUG" in out:
            info(f"git is broken ({out[:80]}), upgrading…")
            _exec_quiet(client,
                "add-apt-repository ppa:git-core/ppa -y 2>/dev/null; "
                "apt-get update -qq 2>/dev/null; "
                "apt-get install -y git 2>/dev/null",
                timeout=180)
            code, git_ver = _exec_quiet(client, "git --version 2>&1")
            # Verify again
            code2, out2 = _exec_quiet(client, f"rm -rf {test_dir} && mkdir {test_dir} && git init {test_dir} 2>&1 && rm -rf {test_dir}")
            if code2 != 0 or "BUG" in out2:
                raise SSHDeployError(
                    f"git is broken on this server and could not be fixed automatically.\n"
                    f"Please run manually: add-apt-repository ppa:git-core/ppa -y && apt-get update && apt-get install -y git\n"
                    f"Error: {out2[:200]}"
                )
        ok(f"{git_ver} ready")

    # 3. unzip
    code, _ = _exec_quiet(client, "which unzip 2>/dev/null")
    if code != 0:
        info("Installing unzip…")
        _exec_quiet(client, "apt-get install -y unzip 2>/dev/null", timeout=60)

    # 4. curl
    code, _ = _exec_quiet(client, "which curl 2>/dev/null")
    if code != 0:
        info("Installing curl…")
        _exec_quiet(client, "apt-get install -y curl 2>/dev/null", timeout=60)

    ok("Server environment ready")


# ── Source download ───────────────────────────────────────────────────────────

def _download_source(client, src_dir: str, agent_id: str,
                     emit: Callable[[str, str], None], log_line: Callable[[str], None]) -> None:
    """
    Download source to src_dir. Tries multiple strategies in order:
    1. git clone (preferred — gets latest)
    2. wget + unzip from GitHub archive (fallback)
    Wipes src_dir first to guarantee a clean state.
    """
    def info(m): emit("info", m)
    def cmd(m):  emit("cmd", m)
    def ok(m):   emit("success", m)

    # Always wipe first
    _exec_quiet(client, f"rm -rf {shlex.quote(src_dir)}")
    _exec_quiet(client, f"mkdir -p $(dirname {shlex.quote(src_dir)})")

    # Strategy 1: git clone
    info(f"Cloning {AGENT_REPO_URL} …")
    cmd(f"git clone {AGENT_REPO_URL} {src_dir}")
    code = _exec_stream(
        client,
        f"git clone {shlex.quote(AGENT_REPO_URL)} {shlex.quote(src_dir)} 2>&1",
        log_line,
    )
    if code == 0:
        ok("Source cloned successfully")
        return

    # Strategy 2: wget zip from GitHub
    info("git clone failed — trying wget download…")
    zip_url = AGENT_REPO_URL.rstrip("/").rstrip(".git") + f"/archive/refs/heads/{AGENT_REPO_BRANCH}.zip"
    tmp_zip = f"/tmp/ga-src-{agent_id[:8]}.zip"
    tmp_extract = f"/tmp/ga-src-{agent_id[:8]}-extract"

    cmd(f"wget {zip_url}")
    code = _exec_stream(
        client,
        f"rm -rf {shlex.quote(tmp_zip)} {shlex.quote(tmp_extract)} "
        f"&& wget -q --show-progress {shlex.quote(zip_url)} -O {shlex.quote(tmp_zip)} 2>&1",
        log_line,
    )
    if code != 0:
        raise SSHDeployError(
            f"Could not download source. Both git clone and wget failed.\n"
            f"Repo: {AGENT_REPO_URL}\n"
            f"Make sure the server has internet access and the repo URL is correct."
        )

    # Extract zip — GitHub zips have a top-level folder like repo-main/
    code = _exec_stream(
        client,
        f"mkdir -p {shlex.quote(tmp_extract)} "
        f"&& unzip -q {shlex.quote(tmp_zip)} -d {shlex.quote(tmp_extract)} 2>&1 "
        f"&& mv {shlex.quote(tmp_extract)}/$(ls {shlex.quote(tmp_extract)} | head -1) {shlex.quote(src_dir)} "
        f"&& rm -rf {shlex.quote(tmp_zip)} {shlex.quote(tmp_extract)}",
        log_line,
    )
    if code != 0:
        raise SSHDeployError("Failed to extract downloaded source archive.")

    ok("Source downloaded and extracted successfully")


# ── Cleanup ───────────────────────────────────────────────────────────────────

def _cleanup(client, src_dir: str, container_name: str, image_tag: str,
             emit: Callable[[str, str], None]) -> None:
    emit("info", "Cleaning up failed deploy…")
    _exec_quiet(client, f"docker stop {container_name} 2>/dev/null; docker rm {container_name} 2>/dev/null")
    _exec_quiet(client, f"docker rmi {shlex.quote(image_tag)} 2>/dev/null")
    _exec_quiet(client, f"rm -rf {shlex.quote(src_dir)}")
    emit("info", "Cleanup complete")


# ── Core blocking deploy ──────────────────────────────────────────────────────

def _deploy_sync(
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str,
    agent_id: str, agent_name: str, system_prompt: str,
    llm: str, api_key: str, temperature: float, mcp_urls: list[str],
    emit: Callable[[str, str], None],
    deploy_strategy: str = "build",
    docker_image: str = "",
    registry_user: str = "",
    registry_token: str = "",
) -> dict:
    def info(m):     emit("info",    m)
    def cmd(m):      emit("cmd",     m)
    def log_line(m): emit("log",     m)
    def ok(m):       emit("success", m)

    src_dir        = "/opt/greater-agents/agent-service"
    container_name = f"agent-{agent_id[:8]}"
    image_tag      = f"agent-{agent_id[:8]}:latest"

    client = _ssh_connect(host, ssh_port, ssh_user, private_key_pem)
    try:
        info(f"Connected to {ssh_user}@{host}:{ssh_port}")

        # ── Step 0: pre-flight ────────────────────────────────────────────────
        _preflight(client, emit)

        # ── Step 1: get the image ─────────────────────────────────────────────
        if deploy_strategy == "pull" and docker_image:
            # Pull from registry — fast path, no build needed
            if registry_user and registry_token:
                registry_host = docker_image.split("/")[0] if "/" in docker_image else "docker.io"
                info(f"Logging into registry {registry_host}…")
                code, out = _exec_quiet(
                    client,
                    f"echo {shlex.quote(registry_token)} | docker login {shlex.quote(registry_host)} -u {shlex.quote(registry_user)} --password-stdin 2>&1",
                    timeout=30,
                )
                if code != 0:
                    raise SSHDeployError(f"Registry login failed: {out}")
                ok("Registry login successful")
            else:
                info("No registry credentials — pulling public image…")

            info(f"Pulling image {docker_image} …")
            cmd(f"docker pull {docker_image}")
            code = _exec_stream(
                client,
                f"docker pull {shlex.quote(docker_image)} 2>&1",
                log_line,
                timeout=300,
            )
            if code != 0:
                raise SSHDeployError("docker pull failed. Check the image URL and registry credentials.")
            ok(f"Image {docker_image} pulled successfully")
            image_tag = docker_image  # use pulled image for docker run

        else:
            # Build on server — download source then build
            _download_source(client, src_dir, agent_id, emit, log_line)
            _exec_quiet(client, f"docker rmi -f {shlex.quote(image_tag)} 2>/dev/null || true")

            info(f"Building Docker image {image_tag} …")
            cmd(f"docker build -t {image_tag} {src_dir}")
            code = _exec_stream(
                client,
                f"DOCKER_BUILDKIT=0 docker build --no-cache -t {shlex.quote(image_tag)} {shlex.quote(src_dir)} 2>&1",
                log_line,
                timeout=600,
            )
            if code != 0:
                raise SSHDeployError("docker build failed — check the build output above")
            ok(f"Image {image_tag} built successfully")

        # ── Step 2: remove any existing container ────────────────────────────
        _exec_quiet(client, f"docker rm -f {container_name} 2>/dev/null || true")

        # ── Step 3: find free port ────────────────────────────────────────────
        host_port = _find_free_port(client, PORT_START, PORT_END)
        info(f"Allocated port {host_port} on {host}")

        # ── Step 4: docker run ────────────────────────────────────────────────
        env_vars = {
            "AGENT_ID":          agent_id,
            "AGENT_NAME":        agent_name,
            "SYSTEM_PROMPT":     system_prompt,
            "AGENT_LLM":         llm,
            "AGENT_API_KEY":     api_key,
            "AGENT_TEMPERATURE": str(temperature),
            "PORT":              "8001",
            "BACKEND_URL":       os.getenv("BACKEND_URL", ""),
        }
        if mcp_urls:
            env_vars["MCP_SERVER_URLS"] = ",".join(mcp_urls)

        env_flags = " ".join(f"-e {shlex.quote(k + '=' + v)}" for k, v in env_vars.items())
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

        # ── Step 5: health check ──────────────────────────────────────────────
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

    except Exception:
        try:
            _cleanup(client, src_dir, container_name, image_tag, emit)
        except Exception:
            pass
        raise
    finally:
        client.close()


def _stop_sync(host: str, ssh_port: int, ssh_user: str, private_key_pem: str, agent_id: str) -> None:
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
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str,
    agent_id: str, agent_name: str, system_prompt: str,
    llm: str, api_key: str, temperature: float,
    mcp_urls: list[str] | None = None,
    deploy_strategy: str = "build",      # "build" | "pull"
    docker_image: str = "",              # used when strategy="pull"
    registry_user: str = "",
    registry_token: str = "",
) -> AsyncGenerator[dict, None]:
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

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
                deploy_strategy=deploy_strategy,
                docker_image=docker_image,
                registry_user=registry_user,
                registry_token=registry_token,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"stage": "done", "message": "Deploy complete", "result": result},
            )
        except SSHDeployError as e:
            loop.call_soon_threadsafe(queue.put_nowait, {"stage": "error", "message": str(e)})
        except Exception as e:
            loop.call_soon_threadsafe(queue.put_nowait, {"stage": "error", "message": f"Unexpected error: {e}"})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    loop.run_in_executor(None, run)
    while True:
        event = await queue.get()
        if event is None:
            break
        yield event


async def stop_agent_streaming(
    host: str, ssh_port: int, ssh_user: str, private_key_pem: str, agent_id: str,
) -> AsyncGenerator[dict, None]:
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

    def emit(stage: str, message: str):
        loop.call_soon_threadsafe(queue.put_nowait, {"stage": stage, "message": message})

    def run():
        try:
            client = _ssh_connect(host, ssh_port, ssh_user, private_key_pem)
            try:
                container_name = f"agent-{agent_id[:8]}"
                image_tag      = f"agent-{agent_id[:8]}:latest"
                src_dir        = "/opt/greater-agents/agent-service"

                emit("info", f"Connected to {ssh_user}@{host}:{ssh_port}")
                emit("cmd",  f"docker stop {container_name}")
                code, out = _exec_quiet(client, f"docker stop {container_name} 2>&1")
                emit("success" if code == 0 else "info",
                     "Container stopped" if code == 0 else f"Not running: {out}")

                emit("cmd", f"docker rm {container_name}")
                code, out = _exec_quiet(client, f"docker rm {container_name} 2>&1")
                emit("success" if code == 0 else "info",
                     "Container removed" if code == 0 else f"Already removed: {out}")

                emit("cmd", f"docker rmi {image_tag}")
                code, out = _exec_quiet(client, f"docker rmi {image_tag} 2>&1")
                emit("success" if code == 0 else "info",
                     f"Image {image_tag} removed" if code == 0 else f"Image not found: {out}")

                emit("cmd", f"rm -rf {src_dir}")
                _exec_quiet(client, f"rm -rf {shlex.quote(src_dir)}")
                emit("success", f"Source directory removed")
                emit("done", "Agent stopped and cleaned up")
            finally:
                client.close()
        except Exception as e:
            emit("error", str(e))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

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
