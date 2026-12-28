
from redis.asyncio import Redis as RedisAsync
from typing import Any, Tuple, Dict, Set

import asyncio
import logging
import json
import app

class EventBroadcaster:
    def __init__(
        self,
        redis: RedisAsync,
        channel: str = "bancho:events",
        queue_size: int = 256,
    ) -> None:
        self.redis = redis
        self.channel = channel
        self.queue_size = queue_size
        self.subscribers: Set[asyncio.Queue[dict]] = set()
        self.task: asyncio.Task | None = None
        self.logger = logging.getLogger("ws_broadcaster")

    def subscribe(self) -> asyncio.Queue[dict]:
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=self.queue_size)
        self.subscribers.add(queue)

        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.listen())

        return queue

    async def unsubscribe(self, queue: asyncio.Queue[dict]) -> None:
        self.subscribers.discard(queue)

        if not self.subscribers:
            await self.stop()

    async def stop(self) -> None:
        self.subscribers.clear()

        if self.task is not None:
            task = self.task
            task.cancel()
            self.task = None
            await asyncio.gather(task, return_exceptions=True)

    def broadcast(self, payload: dict) -> None:
        for queue in list(self.subscribers):
            try:
                if queue.full(): queue.get_nowait()
                queue.put_nowait(payload)
            except (asyncio.QueueFull, asyncio.QueueEmpty):
                pass

    async def listen(self) -> None:
        try:
            while self.subscribers:
                # code nesting :YEP:
                try:
                    async with self.redis.pubsub(ignore_subscribe_messages=True) as pubsub:
                        await pubsub.subscribe(self.channel)
                        self.logger.info(f"Subscribed to pubsub channel '{self.channel}'")

                        async for message in pubsub.listen():
                            await self.on_message(message)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.logger.error(f"Error in event broadcaster: {e}", exc_info=True)
                    await asyncio.sleep(1)
        finally:
            if self.task is asyncio.current_task(): self.task = None
            self.logger.info(f"Unsubscribed from pubsub channel '{self.channel}'")

    async def on_message(self, message: dict) -> None:
        if message.get("type") != "message":
            return
        
        decoded = self.decode_event(message.get("data"))
        if decoded is None:
            return
        
        event_name, args, kwargs = decoded
        if event_name != "bancho_event":
            return
        
        try:
            payload = self.format_event(*args, **kwargs)
        except TypeError as e:
            self.logger.warning(f"Invalid bancho_event payload: {e}")
            return
        
        self.broadcast(payload)

    @staticmethod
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

    @staticmethod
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
