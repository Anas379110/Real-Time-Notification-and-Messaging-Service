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
ABLY_REST = os.environ.get("ABLY_REST_URL", "https://rest.ably.io")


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


async def _server_token(client):
    """MAU accounts require identified clients: basic-auth publish is rejected (40161).
    Mint a short-lived token with clientId notify-server and publish as Bearer."""
    global _tok_cache
    now = int(time.time() * 1000)
    if _tok_cache and _tok_cache[1] > now + 5000:
        return _tok_cache[0]
    name = ABLY_KEY.split(":", 1)[0]
    r = await client.post(f"{ABLY_REST}/keys/{name}/requestToken",
                          json={"keyName": name, "timestamp": now, "ttl": 3600000,
                                "clientId": "notify-server",
                                "capability": json.dumps({"inbox:*": ["publish", "subscribe"]})},
                          auth=tuple(ABLY_KEY.split(":", 1)))
    r.raise_for_status()
    t = r.json()
    _tok_cache = (t["token"], int(t.get("expires", now + 60000)))
    return _tok_cache[0]


_tok_cache = None


async def publish_many(pairs, client=None):
    """pairs: [(user_id, payload)]. One POST per user channel to Ably REST, token auth.
    Returns how many were accepted for publish. Failures are logged, never swallowed."""
    if not pairs:
        return 0
    own = client is None
    client = client or httpx.AsyncClient(timeout=10)
    delivered = 0
    try:
        try:
            token = await _server_token(client)
        except Exception as e:
            print(f"[realtime] Ably token request failed: {type(e).__name__} {e}", flush=True)
            return 0
        for u, p in pairs:
            try:
                r = await client.post(f"{ABLY_REST}/channels/{channel_for(u)}/messages",
                                      json={"name": "item", "data": json.dumps(p), "clientId": "notify-server"},
                                      headers={"Authorization": f"Bearer {token}"})
                if r.status_code < 300:
                    delivered += 1
                else:
                    print(f"[realtime] Ably publish failed for {channel_for(u)}: HTTP {r.status_code} {r.text[:200]}", flush=True)
            except Exception as e:
                print(f"[realtime] Ably publish error for {channel_for(u)}: {type(e).__name__} {e}", flush=True)
        return delivered
    finally:
        if own:
            await client.aclose()
