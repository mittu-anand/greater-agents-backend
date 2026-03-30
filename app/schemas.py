from __future__ import annotations
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict


# ── Farms ─────────────────────────────────────────────────────────────────────
class FarmBase(BaseModel):
    name: str
    description: str = ""
    target_type: str
    deploy_strategy: str = "build"   # "build" | "pull"
    docker_image: str = ""
    registry_user: str = ""
    registry_token: str = ""

class FarmCreate(FarmBase): pass
class FarmUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    deploy_strategy: str | None = None
    docker_image: str | None = None
    registry_user: str | None = None
    registry_token: str | None = None
    kubeconfig: str | None = None

class FarmOut(FarmBase):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: datetime


# ── Agents ────────────────────────────────────────────────────────────────────
class AgentToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    tool_type: str
    name: str
    display_name: str
    config: dict[str, Any]
    source_type: str | None = None
    source_id: str | None = None

class AgentCreate(BaseModel):
    farm_id: str | None = None
    name: str
    description: str = ""
    toolkit: str
    model_id: str = ""
    system_prompt: str = ""
    purpose_tag: str = ""
    trigger_type: str = "manual"
    trigger_config: dict[str, Any] = {}
    temperature: float = 0.7
    tools: list[dict[str, Any]] = []

class AgentAssign(BaseModel):
    farm_id: str
    environment_id: str | None = None

class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    farm_id: str | None
    name: str
    description: str
    status: str
    toolkit: str
    model_id: str
    model_name: str
    provider: str
    server_host: str
    container_id: str
    deployed_at: datetime
    assigned_at: datetime | None
    uptime_seconds: int
    last_run: datetime
    tool_count: int
    purpose_tag: str
    system_prompt: str
    trigger_type: str
    trigger_config: dict[str, Any]
    tools: list[AgentToolOut]
    temperature: float
    image: str


# ── Servers ───────────────────────────────────────────────────────────────────
class ServerCreate(BaseModel):
    host: str
    port: int = 22
    ssh_user: str = "ubuntu"
    conn_type: str = "ssh"
    ssh_key_path: str = ""
    ssh_credential_id: str | None = None
    labels: dict[str, str] = {}

class ServerMaintenancePatch(BaseModel):
    maintenance: bool

class ServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    farm_id: str
    host: str
    port: int
    ssh_user: str
    conn_type: str
    ssh_credential_id: str | None
    container_count: int
    labels: dict[str, str]
    last_tested_at: datetime
    maintenance: bool
    status: str

class ServerTestResult(BaseModel):
    latency_ms: int
    docker_version: str
    disk_free_gb: float


# ── Credentials ───────────────────────────────────────────────────────────────
class CredentialCreate(BaseModel):
    name: str
    provider: str = ""
    cred_type: str = "static"
    secret: str = ""

class CredentialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    farm_id: str
    name: str
    provider: str
    cred_type: str
    created_at: datetime

class CredentialTestResult(BaseModel):
    ok: bool


# ── LLMs (global) ─────────────────────────────────────────────────────────────
class LLMCreate(BaseModel):
    provider: str
    model_name: str
    display_name: str = ""
    api_key: str = ""
    nim_base_url: str = ""
    is_default: bool = False

class LLMOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    provider: str
    model_name: str
    display_name: str
    is_default: bool
    is_global: bool

class FarmLLMAssign(BaseModel):
    is_default: bool = False


# ── Tools ─────────────────────────────────────────────────────────────────────
class ToolCreate(BaseModel):
    name: str
    display_name: str
    tool_type: str
    description: str = ""
    config_schema: dict[str, Any] = {}
    categories: list[str] = []

class ToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    display_name: str
    tool_type: str
    description: str
    categories: list[str]
    config_schema: dict[str, Any]


# ── MCP Servers ───────────────────────────────────────────────────────────────
class McpServerCreate(BaseModel):
    name: str
    display_name: str
    url: str
    auth_type: str = "none"
    auth_header_ref: str | None = None
    nango_connection_id: str | None = None
    description: str = ""
    categories: list[str] = []

class McpServerUpdate(BaseModel):
    display_name: str | None = None
    url: str | None = None
    auth_type: str | None = None
    auth_header_ref: str | None = None
    nango_connection_id: str | None = None
    description: str | None = None
    categories: list[str] | None = None

class McpServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    display_name: str
    url: str
    auth_type: str
    auth_header_ref: str | None
    nango_connection_id: str | None
    description: str
    categories: list[str]
    health_status: str
    last_checked_at: datetime | None
    created_at: datetime

class McpHealthResult(BaseModel):
    healthy: bool
    tool_count: int
    latency_ms: float
    tools: list[dict[str, Any]]
    error: str | None = None


# ── OpenAPI Specs ─────────────────────────────────────────────────────────────
class OpenApiSpecCreate(BaseModel):
    name: str
    display_name: str
    spec_url: str
    auth_type: str = "none"
    auth_header_ref: str | None = None
    description: str = ""
    categories: list[str] = []

class OpenApiSpecOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    display_name: str
    spec_url: str
    spec_content: dict[str, Any] | None
    auth_type: str
    auth_header_ref: str | None
    description: str
    categories: list[str]
    last_synced_at: datetime | None
    created_at: datetime

class OpenApiEndpoint(BaseModel):
    method: str
    path: str
    operation_id: str | None
    summary: str | None
    parameter_count: int


# ── Agent Skills ──────────────────────────────────────────────────────────────
class SkillToolSource(BaseModel):
    source_type: str
    source_id: str
    tool_names: list[str] = []

class AgentSkillCreate(BaseModel):
    name: str
    display_name: str
    description: str = ""
    system_prompt_fragment: str
    tools: list[SkillToolSource] = []
    default_config: dict[str, Any] = {}
    categories: list[str] = []

class AgentSkillUpdate(BaseModel):
    display_name: str | None = None
    description: str | None = None
    system_prompt_fragment: str | None = None
    tools: list[SkillToolSource] | None = None
    default_config: dict[str, Any] | None = None
    categories: list[str] | None = None

class AgentSkillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    display_name: str
    description: str
    system_prompt_fragment: str
    tools: list[Any]
    default_config: dict[str, Any]
    categories: list[str]
    created_at: datetime
    updated_at: datetime

class SkillApply(BaseModel):
    config_override: dict[str, Any] = {}


# ── Runs / Logs ───────────────────────────────────────────────────────────────
class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    agent_id: str
    started_at: datetime
    ended_at: datetime | None
    trigger_type: str
    status: str
    output: Any

class LogLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    ts: datetime
    level: str
    message: str
