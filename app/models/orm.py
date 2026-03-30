import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Boolean, Float, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base

def now_utc() -> datetime:
    return datetime.now(timezone.utc)

def new_id() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"
    id:            Mapped[str]        = mapped_column(String, primary_key=True, default=new_id)
    email:         Mapped[str]        = mapped_column(String, unique=True, nullable=False)
    name:          Mapped[str]        = mapped_column(String, default="")
    picture:       Mapped[str]        = mapped_column(String, default="")
    google_id:     Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    is_verified:   Mapped[bool]       = mapped_column(Boolean, default=False)
    created_at:    Mapped[datetime]   = mapped_column(DateTime(timezone=True), default=now_utc)
    last_login:    Mapped[datetime]   = mapped_column(DateTime(timezone=True), default=now_utc)


class Farm(Base):
    __tablename__ = "farms"
    id:               Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    name:             Mapped[str]      = mapped_column(String, nullable=False)
    description:      Mapped[str]      = mapped_column(Text, default="")
    target_type:      Mapped[str]      = mapped_column(String, nullable=False)
    deploy_strategy:  Mapped[str]      = mapped_column(String, default="build")   # "build" | "pull"
    docker_image:     Mapped[str]      = mapped_column(String, default="")        # e.g. ghcr.io/org/agent-service:latest
    registry_user:    Mapped[str]      = mapped_column(String, default="")
    registry_token:   Mapped[str]      = mapped_column(Text, default="")
    kubeconfig:       Mapped[str]      = mapped_column(Text, default="")   # YAML kubeconfig for kubernetes farms
    created_at:       Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    agents:      Mapped[list["Agent"]]      = relationship(back_populates="farm", foreign_keys="Agent.farm_id")
    servers:     Mapped[list["Server"]]     = relationship(back_populates="farm", cascade="all, delete-orphan")
    credentials: Mapped[list["Credential"]] = relationship(back_populates="farm", cascade="all, delete-orphan")
    llm_assignments: Mapped[list["FarmLLMAssignment"]] = relationship(back_populates="farm", cascade="all, delete-orphan")


class Agent(Base):
    __tablename__ = "agents"
    id:             Mapped[str]           = mapped_column(String, primary_key=True, default=new_id)
    farm_id:        Mapped[str | None]    = mapped_column(String, ForeignKey("farms.id", ondelete="SET NULL"), nullable=True)
    name:           Mapped[str]           = mapped_column(String, nullable=False)
    description:    Mapped[str]           = mapped_column(Text, default="")
    status:         Mapped[str]           = mapped_column(String, default="draft")
    toolkit:        Mapped[str]           = mapped_column(String, nullable=False)
    model_id:       Mapped[str]           = mapped_column(String, default="")
    model_name:     Mapped[str]           = mapped_column(String, default="")
    provider:       Mapped[str]           = mapped_column(String, default="")
    server_host:    Mapped[str]           = mapped_column(String, default="")
    container_id:   Mapped[str]           = mapped_column(String, default="")
    deployed_at:    Mapped[datetime]      = mapped_column(DateTime(timezone=True), default=now_utc)
    assigned_at:    Mapped[datetime|None] = mapped_column(DateTime(timezone=True), nullable=True)
    uptime_seconds: Mapped[int]           = mapped_column(Integer, default=0)
    last_run:       Mapped[datetime]      = mapped_column(DateTime(timezone=True), default=now_utc)
    tool_count:     Mapped[int]           = mapped_column(Integer, default=0)
    purpose_tag:    Mapped[str]           = mapped_column(String, default="")
    system_prompt:  Mapped[str]           = mapped_column(Text, default="")
    trigger_type:   Mapped[str]           = mapped_column(String, default="manual")
    trigger_config: Mapped[dict]          = mapped_column(JSON, default=dict)
    temperature:    Mapped[float]         = mapped_column(Float, default=0.7)
    image:          Mapped[str]           = mapped_column(String, default="")

    farm:             Mapped["Farm | None"]          = relationship(back_populates="agents", foreign_keys=[farm_id])
    tools:            Mapped[list["AgentTool"]]      = relationship(back_populates="agent", cascade="all, delete-orphan")
    runs:             Mapped[list["AgentRun"]]       = relationship(back_populates="agent", cascade="all, delete-orphan")
    logs:             Mapped[list["AgentLog"]]       = relationship(back_populates="agent", cascade="all, delete-orphan")
    skill_assignments:Mapped[list["AgentSkillAssignment"]] = relationship(back_populates="agent", cascade="all, delete-orphan")


class AgentTool(Base):
    __tablename__ = "agent_tools"
    id:           Mapped[str]        = mapped_column(String, primary_key=True, default=new_id)
    agent_id:     Mapped[str]        = mapped_column(String, ForeignKey("agents.id", ondelete="CASCADE"))
    tool_type:    Mapped[str]        = mapped_column(String, nullable=False)
    name:         Mapped[str]        = mapped_column(String, nullable=False)
    display_name: Mapped[str]        = mapped_column(String, default="")
    config:       Mapped[dict]       = mapped_column(JSON, default=dict)
    source_type:  Mapped[str|None]   = mapped_column(String, nullable=True)
    source_id:    Mapped[str|None]   = mapped_column(String, nullable=True)
    agent: Mapped["Agent"] = relationship(back_populates="tools")


class Server(Base):
    __tablename__ = "servers"
    id:              Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    farm_id:         Mapped[str]      = mapped_column(String, ForeignKey("farms.id", ondelete="CASCADE"))
    host:            Mapped[str]      = mapped_column(String, nullable=False)
    port:            Mapped[int]      = mapped_column(Integer, default=22)
    ssh_user:        Mapped[str]      = mapped_column(String, default="ubuntu")
    conn_type:       Mapped[str]      = mapped_column(String, default="ssh")
    ssh_credential_id: Mapped[str|None] = mapped_column(String, ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True)
    container_count: Mapped[int]      = mapped_column(Integer, default=0)
    labels:          Mapped[dict]     = mapped_column(JSON, default=dict)
    last_tested_at:  Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    maintenance:     Mapped[bool]     = mapped_column(Boolean, default=False)
    status:          Mapped[str]      = mapped_column(String, default="unknown")
    farm: Mapped["Farm"] = relationship(back_populates="servers")


class Credential(Base):
    __tablename__ = "credentials"
    id:         Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    farm_id:    Mapped[str]      = mapped_column(String, ForeignKey("farms.id", ondelete="CASCADE"))
    name:       Mapped[str]      = mapped_column(String, nullable=False)
    provider:   Mapped[str]      = mapped_column(String, default="")
    cred_type:  Mapped[str]      = mapped_column(String, default="static")
    secret:     Mapped[str]      = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    farm: Mapped["Farm"] = relationship(back_populates="credentials")


class LLM(Base):
    __tablename__ = "llms"
    id:           Mapped[str]        = mapped_column(String, primary_key=True, default=new_id)
    provider:     Mapped[str]        = mapped_column(String, nullable=False)
    model_name:   Mapped[str]        = mapped_column(String, nullable=False)
    display_name: Mapped[str]        = mapped_column(String, default="")
    api_key:      Mapped[str]        = mapped_column(Text, default="")
    nim_base_url: Mapped[str]        = mapped_column(String, default="")
    is_default:   Mapped[bool]       = mapped_column(Boolean, default=False)
    is_global:    Mapped[bool]       = mapped_column(Boolean, default=True)
    created_by:   Mapped[str|None]   = mapped_column(String, nullable=True)
    farm_assignments: Mapped[list["FarmLLMAssignment"]] = relationship(back_populates="llm", cascade="all, delete-orphan")


class FarmLLMAssignment(Base):
    __tablename__ = "farm_llm_assignments"
    farm_id:    Mapped[str]  = mapped_column(String, ForeignKey("farms.id", ondelete="CASCADE"), primary_key=True)
    llm_id:     Mapped[str]  = mapped_column(String, ForeignKey("llms.id", ondelete="CASCADE"), primary_key=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    farm: Mapped["Farm"] = relationship(back_populates="llm_assignments")
    llm:  Mapped["LLM"]  = relationship(back_populates="farm_assignments")


class Tool(Base):
    __tablename__ = "tools"
    id:            Mapped[str]  = mapped_column(String, primary_key=True, default=new_id)
    name:          Mapped[str]  = mapped_column(String, unique=True, nullable=False)
    display_name:  Mapped[str]  = mapped_column(String, nullable=False)
    tool_type:     Mapped[str]  = mapped_column(String, nullable=False)
    description:   Mapped[str]  = mapped_column(Text, default="")
    categories:    Mapped[list] = mapped_column(JSON, default=list)
    config_schema: Mapped[dict] = mapped_column(JSON, default=dict)


class McpServer(Base):
    __tablename__ = "mcp_servers"
    id:                   Mapped[str]           = mapped_column(String, primary_key=True, default=new_id)
    name:                 Mapped[str]           = mapped_column(String, unique=True, nullable=False)
    display_name:         Mapped[str]           = mapped_column(String, nullable=False)
    url:                  Mapped[str]           = mapped_column(String, nullable=False)
    auth_type:            Mapped[str]           = mapped_column(String, default="none")
    auth_header_ref:      Mapped[str|None]      = mapped_column(String, nullable=True)
    nango_connection_id:  Mapped[str|None]      = mapped_column(String, nullable=True)
    description:          Mapped[str]           = mapped_column(Text, default="")
    categories:           Mapped[list]          = mapped_column(JSON, default=list)
    health_status:        Mapped[str]           = mapped_column(String, default="unknown")
    last_checked_at:      Mapped[datetime|None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at:           Mapped[datetime]      = mapped_column(DateTime(timezone=True), default=now_utc)


class OpenApiSpec(Base):
    __tablename__ = "openapi_specs"
    id:              Mapped[str]           = mapped_column(String, primary_key=True, default=new_id)
    name:            Mapped[str]           = mapped_column(String, unique=True, nullable=False)
    display_name:    Mapped[str]           = mapped_column(String, nullable=False)
    spec_url:        Mapped[str]           = mapped_column(String, nullable=False)
    spec_content:    Mapped[dict|None]     = mapped_column(JSON, nullable=True)
    auth_type:       Mapped[str]           = mapped_column(String, default="none")
    auth_header_ref: Mapped[str|None]      = mapped_column(String, nullable=True)
    description:     Mapped[str]           = mapped_column(Text, default="")
    categories:      Mapped[list]          = mapped_column(JSON, default=list)
    last_synced_at:  Mapped[datetime|None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at:      Mapped[datetime]      = mapped_column(DateTime(timezone=True), default=now_utc)


class AgentSkill(Base):
    __tablename__ = "agent_skills"
    id:                     Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    name:                   Mapped[str]      = mapped_column(String, unique=True, nullable=False)
    display_name:           Mapped[str]      = mapped_column(String, nullable=False)
    description:            Mapped[str]      = mapped_column(Text, default="")
    system_prompt_fragment: Mapped[str]      = mapped_column(Text, nullable=False)
    tools:                  Mapped[list]     = mapped_column(JSON, default=list)
    default_config:         Mapped[dict]     = mapped_column(JSON, default=dict)
    categories:             Mapped[list]     = mapped_column(JSON, default=list)
    created_at:             Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at:             Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    assignments: Mapped[list["AgentSkillAssignment"]] = relationship(back_populates="skill", cascade="all, delete-orphan")


class AgentSkillAssignment(Base):
    __tablename__ = "agent_skill_assignments"
    id:              Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    agent_id:        Mapped[str]      = mapped_column(String, ForeignKey("agents.id", ondelete="CASCADE"))
    skill_id:        Mapped[str]      = mapped_column(String, ForeignKey("agent_skills.id", ondelete="CASCADE"))
    config_override: Mapped[dict]     = mapped_column(JSON, default=dict)
    applied_at:      Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    agent: Mapped["Agent"]      = relationship(back_populates="skill_assignments")
    skill: Mapped["AgentSkill"] = relationship(back_populates="assignments")


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id:           Mapped[str]           = mapped_column(String, primary_key=True, default=new_id)
    agent_id:     Mapped[str]           = mapped_column(String, ForeignKey("agents.id", ondelete="CASCADE"))
    started_at:   Mapped[datetime]      = mapped_column(DateTime(timezone=True), default=now_utc)
    ended_at:     Mapped[datetime|None] = mapped_column(DateTime(timezone=True), nullable=True)
    trigger_type: Mapped[str]           = mapped_column(String, default="manual")
    status:       Mapped[str]           = mapped_column(String, default="running")
    output:       Mapped[dict]          = mapped_column(JSON, default=dict)
    agent: Mapped["Agent"] = relationship(back_populates="runs")


class AgentLog(Base):
    __tablename__ = "agent_logs"
    id:       Mapped[str]      = mapped_column(String, primary_key=True, default=new_id)
    agent_id: Mapped[str]      = mapped_column(String, ForeignKey("agents.id", ondelete="CASCADE"))
    ts:       Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    level:    Mapped[str]      = mapped_column(String, default="info")
    message:  Mapped[str]      = mapped_column(Text, default="")
    agent: Mapped["Agent"] = relationship(back_populates="logs")
