"""Live delivery transports.

ABLY_API_KEY set  -> items are published to Ably (per-user channel) over REST and browsers
                     subscribe directly to Ably with a short-lived JWT this service signs.
unset             -> in-process WebSocket fan-out (single instance), used for local runs and tests.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import httpx

ABLY_KEY = os.environ.get("ABLY_API_KEY", "")
ABLY_REST = os.environ.get("ABLY_REST_URL", "https://main.realtime.ably.net")


def enabled():
    return bool(ABLY_KEY) and ":" in ABLY_KEY


def channel_for(user_id):
    return f"inbox:{user_id}"


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_token(user_id, ttl=3600, key=None, now=None):
    """Ably JWT, HS256 with the app key secret. Capability: subscribe to this user's channel only."""
    key = key or ABLY_KEY
    name, secret = key.split(":", 1)
    iat = int(now if now is not None else time.time())
    head = {"typ": "JWT", "alg": "HS256", "kid": name}
    claims = {"iat": iat, "exp": iat + ttl, "x-ably-capability": json.dumps({channel_for(user_id): ["subscribe"]}), "x-ably-clientId": f"user-{user_id}"}
    msg = _b64(json.dumps(head, separators=(",", ":")).encode()) + "." + _b64(json.dumps(claims, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()
    return msg + "." + _b64(sig)


async def publish_many(pairs, client=None):
    """pairs: [(user_id, payload)]. One batch request to Ably. Returns how many were accepted for publish."""
    if not pairs:
        return 0
    name = ABLY_KEY.split(":", 1)[0]
    specs = [{"channels": [channel_for(u)], "messages": {"name": "item", "data": json.dumps(p)}} for u, p in pairs]
    own = client is None
    client = client or httpx.AsyncClient(timeout=10)
    try:
        r = await client.post(ABLY_REST + "/messages", json=specs, auth=(name, ABLY_KEY.split(":", 1)[1]))
        if r.status_code >= 300:
            return 0
        return len(pairs)
    except Exception:
        return 0
    finally:
        if own:
            await client.aclose()
