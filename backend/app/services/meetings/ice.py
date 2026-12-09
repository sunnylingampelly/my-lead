"""ICE servers for Lead Orbit Meet: Cloudflare's public STUN for every call, plus short-lived Cloudflare Realtime
TURN credentials (relay over UDP, TCP and TLS on port 443) when CLOUDFLARE_TURN_KEY_ID / _API_TOKEN are set.

Without TURN, calls behind strict NATs (common on mobile networks) can fail to connect, so production should set it;
the relay is only used by calls that can't connect directly and is billed per GB by Cloudflare."""
import httpx

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)
STUN = {"urls": ["stun:stun.cloudflare.com:3478"]}
TTL = 6 * 3600
transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here


def turn_configured() -> bool:
    return bool(settings.CLOUDFLARE_TURN_KEY_ID and settings.CLOUDFLARE_TURN_API_TOKEN)


def ice_servers() -> list[dict]:
    if not turn_configured():
        return [STUN]
    url = (f"https://rtc.live.cloudflare.com/v1/turn/keys/{settings.CLOUDFLARE_TURN_KEY_ID}"
           "/credentials/generate-ice-servers")
    try:
        with httpx.Client(timeout=httpx.Timeout(5.0), transport=transport) as c:
            r = c.post(url, json={"ttl": TTL},
                       headers={"Authorization": f"Bearer {settings.CLOUDFLARE_TURN_API_TOKEN}"})
        r.raise_for_status()
        servers = r.json().get("iceServers") or []
        servers = servers if isinstance(servers, list) else [servers]
        return [STUN, *[s for s in servers if isinstance(s, dict) and s.get("urls")]]
    except (httpx.HTTPError, ValueError) as exc:  # the call can still connect directly
        log.warning("meet_turn_credentials_failed", error=str(exc)[:200])
        return [STUN]
