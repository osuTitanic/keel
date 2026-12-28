
from .common.helpers.beatmaps import BeatmapResources
from .common.helpers.filter import ChatFilter
from .common.cache.events import EventQueue
from .common.database import Postgres
from .common.storage import Storage
from .common.config import Config

from redis.asyncio import BlockingConnectionPool as AsyncBlockingConnectionPool
from redis.asyncio import Redis as RedisAsync
from redis import BlockingConnectionPool, Redis
from requests import Session

import logging
import time

config = Config() # type: ignore
database = Postgres(config)

redis = Redis(
    connection_pool=BlockingConnectionPool(
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        password=config.REDIS_PASS,
        max_connections=config.REDIS_POOL_SIZE,
        timeout=config.REDIS_POOL_TIMEOUT
    )
)
redis_async = RedisAsync(
    connection_pool=AsyncBlockingConnectionPool(
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        password=config.REDIS_PASS,
        decode_responses=True,
        max_connections=config.REDIS_POOL_SIZE,
        timeout=config.REDIS_POOL_TIMEOUT
    )
)
storage = Storage(config, cache=redis)
events = EventQueue(
    name='bancho:events',
    connection=redis
)
beatmaps = BeatmapResources(storage, redis)

logger = logging.getLogger('titanic')
startup_time = time.time()

requests = Session()
filters = ChatFilter()
requests.headers.update({
    'User-Agent': f'osuTitanic ({config.DOMAIN_NAME})'
})
