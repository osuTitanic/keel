
from fastapi.websockets import WebSocketDisconnect, WebSocketState
from fastapi import APIRouter, WebSocket
from redis.asyncio import Redis as RedisAsync
from app.security import require_login
from typing import Any, Tuple, Dict, Set
from app.utils import requires

import asyncio
import logging
import json
import app

router = APIRouter()
logger = logging.getLogger("ws")

@router.websocket("/ws", dependencies=[require_login])
@requires("bancho.events.view")
async def event_websocket(websocket: WebSocket):
    await websocket.accept()

    # Close existing unused database session
    websocket.state.db.close()

    # TODO: Instead of opening one redis connection per request,
    #       we'd want to have a shared broadcaster of some sort
    #       to avoid filling up the redis connection pool

    pubsub = app.session.redis_async.pubsub()
    queue = pubsub.subscribe()

    sender_task = asyncio.create_task(event_sender(websocket, queue))
    receiver_task = asyncio.create_task(disconnect_watcher(websocket))

    try:
        done, pending = await asyncio.wait(
            (sender_task, receiver_task),
            return_when=asyncio.FIRST_COMPLETED
        )

        for task in pending:
            task.cancel()

        await asyncio.gather(*pending, return_exceptions=True)

        for task in done:
            exc = task.exception()
            if exc is not None:
                raise exc
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        # ASGI flow error: Transport not initialized or closed
        pass
    except Exception as e:
        logger.error(f"Error in event connection: {e}", exc_info=True)
    finally:
        for task in (sender_task, receiver_task):
            if not task.done():
                task.cancel()

        await asyncio.gather(
            sender_task, receiver_task,
            return_exceptions=True,
        )

        pubsub.unsubscribe(queue)

        if websocket.application_state == WebSocketState.CONNECTED:
            await ensure_ws_closed(websocket)

def format_event(
    user_id: int,
    mode: int | None,
    type: int,
    data: dict,
    is_announcement: bool = False
) -> dict:
    return {
        "user_id": user_id,
        "mode": mode,
        "type": type,
        "data": data
    }

def decode_event(data: Any) -> Tuple[str, Tuple, Dict] | None:
    """Decode an event payload from pubsub safely."""
    try:
        payload = json.loads(data)
    except (TypeError, json.JSONDecodeError) as e:
        return None

    if not isinstance(payload, dict):
        return None

    name = payload.get('event')
    args = payload.get('args', [])
    kwargs = payload.get('kwargs', {})

    if not isinstance(name, str):
        return None

    if not isinstance(args, (list, tuple)):
        return None

    if not isinstance(kwargs, dict):
        return None

    return name, tuple(args), kwargs

async def event_sender(websocket: WebSocket, queue: asyncio.Queue[dict]) -> None:
    while True:
        payload = await queue.get()
        await websocket.send_json(payload)

async def disconnect_watcher(websocket: WebSocket) -> None:
    while True:
        message = await websocket.receive()
        if message.get("type") == "websocket.disconnect":
            return

async def ensure_ws_closed(websocket: WebSocket) -> None:
    try:
        await websocket.close()
    except (WebSocketDisconnect, RuntimeError):
        pass
