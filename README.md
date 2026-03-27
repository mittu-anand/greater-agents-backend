# greater-agent-backend

FastAPI backend for the Greater Agents UI.

## Quick start (local dev)

```bash
cd greater-agent-backend

# 1. Create virtualenv and install deps
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Start postgres + redis in Docker, run migrations, start API
make dev
```

API runs at http://localhost:3001  
Docs at http://localhost:3001/docs

## Docker (full stack)

```bash
make docker-up   # builds and starts everything
make docker-down # stops
make fresh       # wipe volumes and restart clean
make logs        # tail API logs
make psql        # open psql shell
```

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /health | Health check |
| GET/POST | /farms | List / create farms |
| GET/PATCH/DELETE | /farms/{id} | Farm detail |
| GET/POST | /farms/{id}/agents | List / create agents |
| GET/POST | /farms/{id}/servers | List / create servers |
| GET/POST | /farms/{id}/credentials | List / create credentials |
| GET/POST | /farms/{id}/llms | List / create LLMs |
| GET/DELETE | /agents/{id} | Agent detail |
| POST | /agents/{id}/deploy | Deploy agent |
| POST | /agents/{id}/stop | Stop agent |
| POST | /agents/{id}/restart | Restart agent |
| GET | /agents/{id}/runs | Agent run history |
| GET | /agents/{id}/logs | Agent logs |
| POST | /servers/{id}/test | Test server connectivity |
| PATCH | /servers/{id}/maintenance | Toggle maintenance |
| DELETE | /servers/{id} | Delete server |
| POST | /credentials/{id}/test | Test credential |
| DELETE | /credentials/{id} | Delete credential |
| POST | /llms/{id}/default | Set default LLM |
| DELETE | /llms/{id} | Delete LLM |
| GET/POST | /tools | List / register tools |
| WS | /ws/farms/{id}/events | Real-time farm events |
