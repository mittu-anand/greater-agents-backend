import asyncio
import json
from datetime import datetime, timezone
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.redis_client import get_redis

router = APIRouter(tags=["websocket"])

@router.websocket("/ws/farms/{farm_id}/events")
async def farm_events(websocket: WebSocket, farm_id: str):
    await websocket.accept()
    redis = await get_redis()
    channel = f"farm:{farm_id}:events"
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel)
    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                await websocket.send_text(message["data"])
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.close()
