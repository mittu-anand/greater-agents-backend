"""
Kubernetes deployment for agents.

Each agent gets:
  - A Deployment (1 replica, the agent container)
  - A Service (NodePort — exposes the agent on a port accessible from outside)

The kubeconfig is stored as a credential in the farm.
Secret path: /farms/{farm_id}/kubeconfig
"""

import asyncio
import logging
import yaml
import tempfile
import os
from typing import AsyncGenerator, Callable

log = logging.getLogger("k8s_deploy")

NAMESPACE = "greater-agents"
NODE_PORT_START = 30000
NODE_PORT_END   = 32767


class K8sDeployError(Exception):
    pass


def _get_k8s_clients(kubeconfig_content: str):
    """Return (AppsV1Api, CoreV1Api) configured with the given kubeconfig."""
    try:
        from kubernetes import client, config as k8s_config
        import io
    except ImportError:
        raise K8sDeployError("kubernetes package not installed — run: pip install kubernetes")

    # Write kubeconfig to a temp file
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(kubeconfig_content)
        kubeconfig_path = f.name

    try:
        k8s_config.load_kube_config(config_file=kubeconfig_path)
    finally:
        os.unlink(kubeconfig_path)

    return client.AppsV1Api(), client.CoreV1Api()


def _ensure_namespace(core_v1, namespace: str) -> None:
    from kubernetes import client
    try:
        core_v1.read_namespace(namespace)
    except Exception:
        core_v1.create_namespace(client.V1Namespace(
            metadata=client.V1ObjectMeta(name=namespace)
        ))


def _find_free_nodeport(core_v1, namespace: str) -> int:
    """Find a NodePort not currently in use."""
    services = core_v1.list_namespaced_service(namespace)
    used = set()
    for svc in services.items:
        if svc.spec.ports:
            for p in svc.spec.ports:
                if p.node_port:
                    used.add(p.node_port)
    for port in range(NODE_PORT_START, NODE_PORT_END + 1):
        if port not in used:
            return port
    raise K8sDeployError(f"No free NodePort in range {NODE_PORT_START}-{NODE_PORT_END}")


def _deploy_sync(
    kubeconfig: str,
    agent_id: str,
    agent_name: str,
    system_prompt: str,
    llm: str,
    api_key: str,
    temperature: float,
    docker_image: str,
    mcp_urls: list[str],
    emit: Callable[[str, str], None],
) -> dict:
    from kubernetes import client

    def info(m):    emit("info",    m)
    def cmd(m):     emit("cmd",     m)
    def ok(m):      emit("success", m)

    name = f"agent-{agent_id[:8]}"
    labels = {"app": name, "managed-by": "greater-agents"}

    info("Connecting to Kubernetes cluster…")
    apps_v1, core_v1 = _get_k8s_clients(kubeconfig)
    ok("Connected to cluster")

    # Ensure namespace exists
    info(f"Ensuring namespace '{NAMESPACE}'…")
    _ensure_namespace(core_v1, NAMESPACE)

    # Find free NodePort
    node_port = _find_free_nodeport(core_v1, NAMESPACE)
    info(f"Allocated NodePort {node_port}")

    # Build env vars
    env_vars = [
        client.V1EnvVar(name="AGENT_ID",          value=agent_id),
        client.V1EnvVar(name="AGENT_NAME",         value=agent_name),
        client.V1EnvVar(name="SYSTEM_PROMPT",      value=system_prompt),
        client.V1EnvVar(name="AGENT_LLM",          value=llm),
        client.V1EnvVar(name="AGENT_API_KEY",      value=api_key),
        client.V1EnvVar(name="AGENT_TEMPERATURE",  value=str(temperature)),
        client.V1EnvVar(name="PORT",               value="8001"),
        client.V1EnvVar(name="BACKEND_URL",        value=os.getenv("BACKEND_URL", "")),
    ]
    if mcp_urls:
        env_vars.append(client.V1EnvVar(name="MCP_SERVER_URLS", value=",".join(mcp_urls)))

    # ── Deployment ────────────────────────────────────────────────────────────
    deployment = client.V1Deployment(
        metadata=client.V1ObjectMeta(name=name, namespace=NAMESPACE, labels=labels),
        spec=client.V1DeploymentSpec(
            replicas=1,
            selector=client.V1LabelSelector(match_labels=labels),
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels=labels),
                spec=client.V1PodSpec(
                    containers=[client.V1Container(
                        name=name,
                        image=docker_image,
                        ports=[client.V1ContainerPort(container_port=8001)],
                        env=env_vars,
                        resources=client.V1ResourceRequirements(
                            requests={"memory": "512Mi", "cpu": "200m"},
                            limits={"memory": "1Gi", "cpu": "1000m"},
                        ),
                        liveness_probe=client.V1Probe(
                            http_get=client.V1HTTPGetAction(path="/health", port=8001),
                            initial_delay_seconds=30,
                            period_seconds=60,
                            timeout_seconds=10,
                            failure_threshold=3,
                        ),
                    )],
                ),
            ),
        ),
    )

    cmd(f"kubectl apply deployment/{name}")
    try:
        apps_v1.read_namespaced_deployment(name, NAMESPACE)
        apps_v1.replace_namespaced_deployment(name, NAMESPACE, deployment)
        info("Updated existing deployment")
    except Exception:
        apps_v1.create_namespaced_deployment(NAMESPACE, deployment)
        info("Created new deployment")

    # ── Service (NodePort) ────────────────────────────────────────────────────
    cmd(f"kubectl apply service/{name} NodePort:{node_port}")
    try:
        existing_svc = core_v1.read_namespaced_service(name, NAMESPACE)
        # Reuse the existing NodePort if service already exists
        existing_ports = existing_svc.spec.ports or []
        if existing_ports and existing_ports[0].node_port:
            node_port = existing_ports[0].node_port
            info(f"Reusing existing NodePort {node_port}")
        # Delete and recreate to avoid immutable field conflicts
        core_v1.delete_namespaced_service(name, NAMESPACE)
    except Exception:
        pass  # service doesn't exist yet

    service = client.V1Service(
        metadata=client.V1ObjectMeta(name=name, namespace=NAMESPACE, labels=labels),
        spec=client.V1ServiceSpec(
            selector=labels,
            type="NodePort",
            ports=[client.V1ServicePort(
                port=8001,
                target_port=8001,
                node_port=node_port,
            )],
        ),
    )
    core_v1.create_namespaced_service(NAMESPACE, service)

    ok(f"Deployment and Service created")

    # ── Wait for rollout ──────────────────────────────────────────────────────
    info("Waiting for pod to become ready…")
    import time
    deadline = time.monotonic() + 120
    ready = False
    while time.monotonic() < deadline:
        dep = apps_v1.read_namespaced_deployment(name, NAMESPACE)
        if dep.status.ready_replicas and dep.status.ready_replicas >= 1:
            ready = True
            break
        time.sleep(5)
        info("  still starting…")

    if not ready:
        # Get pod logs for diagnosis
        pods = core_v1.list_namespaced_pod(NAMESPACE, label_selector=f"app={name}")
        logs = ""
        if pods.items:
            try:
                logs = core_v1.read_namespaced_pod_log(pods.items[0].metadata.name, NAMESPACE, tail_lines=20)
            except Exception:
                pass
        raise K8sDeployError(f"Pod did not become ready within 120s.\nLogs:\n{logs}")

    # Get node IP
    nodes = core_v1.list_node()
    node_ip = ""
    for node in nodes.items:
        for addr in (node.status.addresses or []):
            if addr.type == "ExternalIP":
                node_ip = addr.address
                break
        if node_ip:
            break
    if not node_ip:
        # Fall back to InternalIP
        for node in nodes.items:
            for addr in (node.status.addresses or []):
                if addr.type == "InternalIP":
                    node_ip = addr.address
                    break

    agent_url = f"http://{node_ip}:{node_port}"
    ok(f"Agent is ready at {agent_url}")

    return {
        "container_id": name,
        "container_name": name,
        "host_port": node_port,
        "agent_url": agent_url,
        "image_tag": docker_image,
    }


def _stop_sync(kubeconfig: str, agent_id: str) -> None:
    name = f"agent-{agent_id[:8]}"
    apps_v1, core_v1 = _get_k8s_clients(kubeconfig)
    try:
        apps_v1.delete_namespaced_deployment(name, NAMESPACE)
    except Exception:
        pass
    try:
        core_v1.delete_namespaced_service(name, NAMESPACE)
    except Exception:
        pass
    log.info("Deleted K8s deployment/service %s", name)


# ── Async streaming wrappers ──────────────────────────────────────────────────

async def deploy_agent_k8s_streaming(
    kubeconfig: str,
    agent_id: str,
    agent_name: str,
    system_prompt: str,
    llm: str,
    api_key: str,
    temperature: float,
    docker_image: str,
    mcp_urls: list[str] | None = None,
) -> AsyncGenerator[dict, None]:
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

    def emit(stage: str, message: str):
        loop.call_soon_threadsafe(queue.put_nowait, {"stage": stage, "message": message})

    def run():
        try:
            result = _deploy_sync(
                kubeconfig=kubeconfig, agent_id=agent_id, agent_name=agent_name,
                system_prompt=system_prompt, llm=llm, api_key=api_key,
                temperature=temperature, docker_image=docker_image,
                mcp_urls=mcp_urls or [], emit=emit,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"stage": "done", "message": "Deploy complete", "result": result},
            )
        except K8sDeployError as e:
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


async def stop_agent_k8s(kubeconfig: str, agent_id: str) -> None:
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _stop_sync, kubeconfig, agent_id)
