"""The signalling hub: who is in each meeting room right now, and a message channel per room, shared by every API
worker process through Redis (pub/sub plus a presence hash). Tests and single-process development use the in-memory
hub. Messages are small JSON (WebRTC offers, answers and ICE candidates, chat lines, mute states)."""
import asyncio
import json
import time

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)
STALE = 75  # seconds without a heartbeat after which a presence entry is ignored (a crashed worker)


class MemoryHub:
    def __init__(self):
        self.rooms: dict[str, dict[str, dict]] = {}
        self.subs: dict[str, set[asyncio.Queue]] = {}

    async def enter(self, room: str, pid: str, info: dict) -> None:
        self.rooms.setdefault(room, {})[pid] = {**info, "seen": time.time()}

    async def touch(self, room: str, pid: str) -> None:
        if pid in self.rooms.get(room, {}):
            self.rooms[room][pid]["seen"] = time.time()

    async def leave(self, room: str, pid: str) -> None:
        self.rooms.get(room, {}).pop(pid, None)

    async def present(self, room: str) -> dict[str, dict]:
        return dict(self.rooms.get(room, {}))

    async def publish(self, room: str, msg: dict) -> None:
        for q in list(self.subs.get(room, ())):
            q.put_nowait(msg)

    async def subscribe(self, room: str):
        q: asyncio.Queue = asyncio.Queue()
        self.subs.setdefault(room, set()).add(q)
        return _MemorySub(self, room, q)


class _MemorySub:
    def __init__(self, hub: MemoryHub, room: str, q: asyncio.Queue):
        self.hub, self.room, self.q = hub, room, q

    async def get(self) -> dict:
        return await self.q.get()

    async def close(self) -> None:
        self.hub.subs.get(self.room, set()).discard(self.q)


class RedisHub:
    def __init__(self, url: str):
        import redis.asyncio as aioredis

        self.r = aioredis.Redis.from_url(url, decode_responses=True)

    def _key(self, room: str) -> str:
        return f"meet:{room}:who"

    async def enter(self, room: str, pid: str, info: dict) -> None:
        await self.r.hset(self._key(room), pid, json.dumps({**info, "seen": time.time()}))
        await self.r.expire(self._key(room), 12 * 3600)

    async def touch(self, room: str, pid: str) -> None:
        raw = await self.r.hget(self._key(room), pid)
        if raw:
            await self.r.hset(self._key(room), pid, json.dumps({**json.loads(raw), "seen": time.time()}))

    async def leave(self, room: str, pid: str) -> None:
        await self.r.hdel(self._key(room), pid)

    async def present(self, room: str) -> dict[str, dict]:
        now = time.time()
        out = {}
        for pid, raw in (await self.r.hgetall(self._key(room))).items():
            info = json.loads(raw)
            if now - float(info.get("seen") or 0) < STALE:
                out[pid] = info
        return out

    async def publish(self, room: str, msg: dict) -> None:
        await self.r.publish(f"meet:{room}", json.dumps(msg))

    async def subscribe(self, room: str):
        ps = self.r.pubsub()
        await ps.subscribe(f"meet:{room}")
        return _RedisSub(ps)


class _RedisSub:
    def __init__(self, ps):
        self.ps = ps

    async def get(self) -> dict:
        while True:
            m = await self.ps.get_message(ignore_subscribe_messages=True, timeout=30)
            if m and m.get("type") == "message":
                try:
                    return json.loads(m["data"])
                except ValueError:
                    continue

    async def close(self) -> None:
        try:
            await self.ps.unsubscribe()
            await self.ps.aclose()
        except Exception as exc:  # noqa: BLE001 - the socket is going away anyway
            log.debug("meet_unsubscribe_failed", error=str(exc)[:100])


_hub = None


def hub():
    global _hub
    if _hub is None:
        if settings.ENVIRONMENT == "test" or settings.CELERY_TASK_ALWAYS_EAGER:
            _hub = MemoryHub()
        else:
            try:
                import redis

                redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5).ping()
                _hub = RedisHub(settings.REDIS_URL)
            except Exception:  # noqa: BLE001 - one process: the in-memory hub is enough
                log.warning("meet_hub_redis_unavailable_using_memory")
                _hub = MemoryHub()
    return _hub
