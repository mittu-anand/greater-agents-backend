import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import engine, Base
from app.routers import farms, agents, servers, credentials, llms, tools, ws
from app.routers import mcp_servers, openapi_specs, skills, auth
from app.routers.agents import ws_deploy_router
import app.models.orm  # noqa


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        from app.seed import seed
        await seed()
    except Exception as e:
        print(f"Seed skipped: {e}")

    # Start background health monitor
    from app.services.health_monitor import run_health_monitor
    monitor_task = asyncio.create_task(run_health_monitor())

    yield

    monitor_task.cancel()
    try:
        await monitor_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="Greater Agent Backend", version="0.2.0", lifespan=lifespan, redirect_slashes=False)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

PREFIX = "/api"

app.include_router(farms.router,        prefix=PREFIX)
app.include_router(agents.router,       prefix=PREFIX)
app.include_router(servers.router,      prefix=PREFIX)
app.include_router(credentials.router,  prefix=PREFIX)
app.include_router(llms.router,         prefix=PREFIX)
app.include_router(tools.router,        prefix=PREFIX)
app.include_router(mcp_servers.router,  prefix=PREFIX)
app.include_router(openapi_specs.router,prefix=PREFIX)
app.include_router(skills.router,       prefix=PREFIX)
app.include_router(auth.router,         prefix=PREFIX)
app.include_router(ws.router)
app.include_router(ws_deploy_router)  # /ws/agents/{id}/deploy — no prefix


@app.get("/health")
async def health():
    return {"status": "ok"}
