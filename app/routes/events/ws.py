
from .ws_broadcaster import EventBroadcaster
from fastapi.websockets import WebSocketDisconnect, WebSocketState
from fastapi import APIRouter, WebSocket
from app.security import require_login
from app.utils import requires


import asyncio
import logging
import json
import app

router = APIRouter()
logger = logging.getLogger("ws")

broadcaster = EventBroadcaster(
    redis=app.session.redis_async,
    channel=app.session.events.name,
)

@router.websocket("/ws", dependencies=[require_login])
@requires("bancho.events.view")
async def event_websocket(websocket: WebSocket):
    await websocket.accept()

    # Close existing unused database session
    websocket.state.db.close()

    queue = broadcaster.subscribe()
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
        await broadcaster.unsubscribe(queue)

        if websocket.application_state == WebSocketState.CONNECTED:
            await ensure_ws_closed(websocket)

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
