from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

HEARTBEAT_KEY = "operate_ai:health:scheduled_worker"
HEARTBEAT_INTERVAL = 15
HEARTBEAT_TTL = 120


def heartbeat_store(url: str) -> Redis:
    return Redis.from_url(
        url, socket_connect_timeout=1, socket_timeout=1, retry=Retry(NoBackoff(), 0)
    )
