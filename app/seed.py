"""Run with: python -m app.seed"""
import asyncio
from datetime import datetime, timezone
from app.database import AsyncSessionLocal
from app.models.orm import Farm, Agent, Server, LLM, Tool, AgentTool

FARMS = [
    {"id": "farm-1", "name": "GPU Cluster Alpha",  "description": "Primary GPU farm for LLM workloads", "target_type": "dedicated_servers"},
    {"id": "farm-2", "name": "K8s Production",      "description": "Kubernetes-based production farm",   "target_type": "kubernetes"},
]

LLMS = [
    {"id": "llm-1", "farm_id": "farm-1", "provider": "OpenAI",    "model_name": "gpt-4o",            "display_name": "GPT-4o",            "is_default": True},
    {"id": "llm-2", "farm_id": "farm-1", "provider": "Anthropic", "model_name": "claude-3-5-sonnet", "display_name": "Claude 3.5 Sonnet", "is_default": False},
    {"id": "llm-3", "farm_id": "farm-2", "provider": "Google",    "model_name": "gemini-1.5-pro",    "display_name": "Gemini 1.5 Pro",    "is_default": True},
]

AGENTS = [
    {"id": "agent-1", "farm_id": "farm-1", "name": "devops-sentinel",  "description": "Monitors CI/CD pipelines",  "status": "running", "toolkit": "LangGraph", "model_id": "llm-1", "model_name": "gpt-4o",           "provider": "OpenAI",    "server_host": "10.0.0.1",  "container_id": "abc123def456", "uptime_seconds": 3600,  "tool_count": 2, "purpose_tag": "DevOps",       "system_prompt": "You are a DevOps agent.", "trigger_type": "webhook",  "trigger_config": {"path": "/hooks/ci"},          "temperature": 0.3, "image": "greater-agents/devops:latest"},
    {"id": "agent-2", "farm_id": "farm-1", "name": "data-harvester",   "description": "ETL pipeline agent",        "status": "idle",    "toolkit": "CrewAI",    "model_id": "llm-2", "model_name": "claude-3-5-sonnet","provider": "Anthropic", "server_host": "10.0.0.2",  "container_id": "def456abc789", "uptime_seconds": 7200,  "tool_count": 1, "purpose_tag": "Data Pipeline","system_prompt": "You are a data agent.",   "trigger_type": "schedule", "trigger_config": {"cron": "0 9 * * 1-5"},       "temperature": 0.5, "image": "greater-agents/data:latest"},
    {"id": "agent-3", "farm_id": "farm-2", "name": "support-bot",      "description": "Customer support agent",    "status": "error",   "toolkit": "AutoGen",   "model_id": "llm-3", "model_name": "gemini-1.5-pro",  "provider": "Google",    "server_host": "k8s-node-1", "container_id": "ghi789jkl012", "uptime_seconds": 0,     "tool_count": 1, "purpose_tag": "Support",      "system_prompt": "You are a support agent.","trigger_type": "event",    "trigger_config": {"topic": "support.tickets"},  "temperature": 0.7, "image": "greater-agents/support:latest"},
]

SERVERS = [
    {"id": "srv-1", "farm_id": "farm-1", "host": "10.0.0.1", "port": 22, "ssh_user": "ubuntu", "conn_type": "ssh",        "container_count": 3, "labels": {"gpu": "true",  "region": "us-east"}, "status": "online",   "maintenance": False},
    {"id": "srv-2", "farm_id": "farm-1", "host": "10.0.0.2", "port": 22, "ssh_user": "ubuntu", "conn_type": "docker_api", "container_count": 1, "labels": {"gpu": "false"},                       "status": "online",   "maintenance": False},
    {"id": "srv-3", "farm_id": "farm-2", "host": "k8s-node-1","port": 22, "ssh_user": "ubuntu", "conn_type": "ssh",        "container_count": 5, "labels": {"role": "worker"},                     "status": "online",   "maintenance": False},
]

TOOLS = [
    {"id": "tool-1", "name": "github-mcp",   "display_name": "GitHub",     "tool_type": "mcp",      "description": "Interact with GitHub repos, PRs, and issues.",  "categories": ["devops", "workflow"],    "config_schema": {"url": {"type": "string", "required": True}}},
    {"id": "tool-2", "name": "jira-mcp",     "display_name": "Jira",       "tool_type": "mcp",      "description": "Create and update Jira tickets.",                "categories": ["workflow", "support"],   "config_schema": {"url": {"type": "string", "required": True}}},
    {"id": "tool-3", "name": "slack-mcp",    "display_name": "Slack",      "tool_type": "mcp",      "description": "Send messages and read channels.",               "categories": ["communication"],         "config_schema": {"url": {"type": "string", "required": True}}},
    {"id": "tool-4", "name": "postgres-api", "display_name": "PostgreSQL", "tool_type": "openapi",  "description": "Query and mutate PostgreSQL via REST.",          "categories": ["data"],                  "config_schema": {"spec_url": {"type": "string", "required": True}}},
    {"id": "tool-5", "name": "k8s-function", "display_name": "Kubernetes", "tool_type": "function", "description": "Manage Kubernetes deployments and pods.",        "categories": ["devops"],                "config_schema": {}},
]

AGENT_TOOLS = [
    {"id": "at-1", "agent_id": "agent-1", "tool_type": "mcp",     "name": "github-mcp",   "display_name": "GitHub",     "config": {"url": "ws://mcp.local:3000"}},
    {"id": "at-2", "agent_id": "agent-1", "tool_type": "mcp",     "name": "slack-mcp",    "display_name": "Slack",      "config": {"url": "ws://mcp.local:3001"}},
    {"id": "at-3", "agent_id": "agent-2", "tool_type": "openapi", "name": "postgres-api", "display_name": "PostgreSQL", "config": {"spec_url": "http://api.local/openapi.json"}},
    {"id": "at-4", "agent_id": "agent-3", "tool_type": "mcp",     "name": "jira-mcp",     "display_name": "Jira",       "config": {"url": "ws://mcp.local:3002"}},
]

now = datetime.now(timezone.utc)

async def seed():
    async with AsyncSessionLocal() as db:
        # Skip if already seeded
        from sqlalchemy import select, text
        result = await db.execute(select(Farm).limit(1))
        if result.scalar_one_or_none():
            print("Already seeded — skipping.")
            return

        for d in FARMS:
            db.add(Farm(**d, created_at=now))
        for d in LLMS:
            db.add(LLM(**d))
        for d in AGENTS:
            db.add(Agent(**d, deployed_at=now, last_run=now))
        for d in SERVERS:
            db.add(Server(**d, last_tested_at=now))
        for d in TOOLS:
            db.add(Tool(**d))
        for d in AGENT_TOOLS:
            db.add(AgentTool(**d))

        await db.commit()
        print(f"Seeded: {len(FARMS)} farms, {len(AGENTS)} agents, {len(SERVERS)} servers, {len(LLMS)} LLMs, {len(TOOLS)} tools")

if __name__ == "__main__":
    asyncio.run(seed())
